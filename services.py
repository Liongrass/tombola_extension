import asyncio
import json
import math
import secrets
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from uuid import uuid4

from fastapi import HTTPException
from lnbits.core.crud import get_standalone_payment, get_wallet
from lnbits.core.crud.payments import update_payment
from lnbits.core.models import CreateInvoice, Payment, PaymentState
from lnbits.core.models.wallets import Wallet, WalletType
from lnbits.core.services import (
    create_invoice,
    create_payment_request,
    pay_invoice,
    websocket_updater,
)
from lnbits.settings import settings
from lnbits.task_manager import task_manager
from loguru import logger

from .crud import (
    claim_sale,
    create_sale,
    create_ticket,
    get_pending_sales,
    get_sale_by_hash,
    get_sale_tickets,
    get_ticket,
    get_tickets,
    get_tombola,
    get_tombola_stats,
    set_tombola_winner,
    ticket_number_exists,
    update_sale,
)
from .models import (
    SALE_LATE,
    SALE_PAID,
    SALE_PENDING,
    SPLIT_DONE,
    SPLIT_FAILED,
    TOMBOLA_CLOSED,
    TOMBOLA_DRAWN,
    TOMBOLA_OPEN,
    CreateSale,
    CreateTombola,
    DisplayView,
    ReceiptPrint,
    Sale,
    SaleResponse,
    TapToPay,
    Ticket,
    Tombola,
    TombolaPublic,
    TombolaStats,
    TombolaWithStats,
    Winner,
    format_code,
    ticket_number,
)

# Unpaid Lightning invoices and fiat checkouts expire after this long.
SALE_EXPIRY_SECONDS = 15 * 60
# 8 hex characters: a 6-character ticket number plus 2 check characters.
TICKET_CODE_BYTES = 4
SALE_SECRET_BYTES = 16

# One lock for all fulfilment: the invoice listener and a device polling the same
# sale must not both issue tickets or both move the pot share.
_fulfil_lock = asyncio.Lock()


def _error(status: HTTPStatus, detail: str) -> HTTPException:
    return HTTPException(status_code=status, detail=detail)


# ---------------------------------------------------------------- settings


async def validate_tombola_wallets(user_id: str, data: CreateTombola) -> None:
    """All wallets must belong to the organizer and be of the right kind."""
    for wallet_id, label in (
        (data.wallet, "Organizer wallet"),
        (data.pot_wallet, "Pot wallet"),
    ):
        wallet = await get_wallet(wallet_id)
        if not wallet or wallet.user != user_id:
            raise _error(HTTPStatus.FORBIDDEN, f"{label} does not belong to you.")
        if not wallet.is_lightning_wallet:
            raise _error(HTTPStatus.BAD_REQUEST, f"{label} must be a Lightning wallet.")

    if not data.fiat_provider:
        return
    if data.fiat_provider not in settings.get_fiat_providers_for_user(user_id):
        raise _error(
            HTTPStatus.BAD_REQUEST,
            f"Fiat provider '{data.fiat_provider}' is not enabled for you.",
        )
    for fiat_wallet_id, label in (
        (data.fiat_wallet_id, "Organizer fiat wallet"),
        (data.fiat_pot_wallet_id, "Pot fiat wallet"),
    ):
        if not fiat_wallet_id:
            raise _error(
                HTTPStatus.BAD_REQUEST, f"Select a {data.currency} {label.lower()}."
            )
        wallet = await get_wallet(fiat_wallet_id)
        if not wallet or wallet.user != user_id:
            raise _error(HTTPStatus.FORBIDDEN, f"{label} does not belong to you.")
        if not _is_fiat_wallet(wallet, data.currency):
            raise _error(
                HTTPStatus.BAD_REQUEST,
                f"{label} must be a fiat wallet in {data.currency}.",
            )


def _is_fiat_wallet(wallet: Wallet | None, currency: str) -> bool:
    return bool(
        wallet
        and wallet.wallet_type == WalletType.FIAT.value
        and (wallet.currency or "").upper() == currency.upper()
    )


async def _owned_fiat_wallet(tombola: Tombola, wallet_id: str | None) -> Wallet | None:
    """A fiat wallet still valid for this tombola (same owner, same currency)."""
    if not wallet_id:
        return None
    wallet = await get_wallet(wallet_id)
    owner = await get_wallet(tombola.wallet)
    if not owner or not wallet or wallet.user != owner.user:
        return None
    return wallet if _is_fiat_wallet(wallet, tombola.currency) else None


# ------------------------------------------------------------------- views


def sale_amount(tombola: Tombola, quantity: int) -> float:
    amount = tombola.ticket_price * quantity
    if not tombola.is_fiat:
        return float(math.ceil(round(amount, 6)))
    return round(amount, 2)


async def tombola_stats(tombola: Tombola) -> TombolaStats:
    stats = await get_tombola_stats(tombola.id)
    # Only count payments that could still arrive; abandoned ones expire.
    stats.pending_count = recently_pending(await get_pending_sales(tombola.id))
    return stats


async def get_winner(tombola: Tombola) -> Winner | None:
    if not tombola.winner_ticket_id:
        return None
    ticket = await get_ticket(tombola.winner_ticket_id)
    if not ticket:
        return None
    return Winner(code=ticket.code, sale_id=ticket.sale_id, drawn_at=tombola.drawn_at)


async def with_stats(tombola: Tombola) -> TombolaWithStats:
    return TombolaWithStats(
        **tombola.model_dump(),
        stats=await tombola_stats(tombola),
        winner=await get_winner(tombola),
    )


async def public_view(tombola: Tombola) -> TombolaPublic:
    stats = await tombola_stats(tombola)
    winner = await get_winner(tombola)
    options = tombola.allowed_quantities()
    return TombolaPublic(
        id=tombola.id,
        name=tombola.name,
        description=tombola.description,
        print_comment=tombola.print_comment,
        currency=tombola.currency,
        ticket_price=tombola.ticket_price,
        pot_percent=tombola.pot_percent,
        quantity_mode=tombola.quantity_mode,
        min_tickets=tombola.min_tickets,
        max_tickets=tombola.max_tickets,
        quantity_options=options or [],
        fiat_enabled=tombola.fiat_enabled,
        stripe_card_payments=bool(
            tombola.fiat_enabled
            and tombola.fiat_provider == "stripe"
            and tombola.stripe_card_payments
        ),
        status=tombola.status,
        tickets_sold=stats.tickets_sold,
        total_amount=stats.total_amount,
        pot_amount=stats.pot_amount,
        # Only the ticket number: the check characters confirm a claim.
        winner_code=ticket_number(winner.code) if winner else None,
    )


async def display_view(tombola: Tombola) -> DisplayView:
    stats = await get_tombola_stats(tombola.id)
    winner = await get_winner(tombola)
    return DisplayView(
        display_id=tombola.display_id or "",
        name=tombola.name,
        currency=tombola.currency,
        tickets_sold=stats.tickets_sold,
        total_amount=stats.total_amount,
        status=tombola.status,
        winner_code=ticket_number(winner.code) if winner else None,
    )


async def broadcast_status(tombola_id: str) -> None:
    """Tell the selling device and the venue display that something changed.

    LNbits lets anyone post to a websocket channel, so both pages treat this
    only as a cue to reload from the API, never as data. The display has its own
    channel so that it never learns the selling ID.
    """
    tombola = await get_tombola(tombola_id)
    if not tombola:
        return
    payload = json.dumps({"type": "tombola_status"})
    channels = [tombola.id] + ([tombola.display_id] if tombola.display_id else [])
    for channel in channels:
        try:
            await websocket_updater(channel, payload)
        except Exception as exc:
            logger.warning(f"tombola: status broadcast failed: {exc!s}")


# ------------------------------------------------------------------- sales


async def start_sale(tombola: Tombola, data: CreateSale) -> SaleResponse:
    if tombola.status != TOMBOLA_OPEN:
        raise _error(HTTPStatus.CONFLICT, "Ticket sales are closed.")
    if not tombola.is_allowed_quantity(data.quantity):
        raise _error(HTTPStatus.BAD_REQUEST, "That number of tickets is not offered.")

    amount = sale_amount(tombola, data.quantity)
    plural = "ticket" if data.quantity == 1 else "tickets"
    memo = f"{tombola.name}: {data.quantity} {plural}"
    extra = {
        "tag": "tombola",
        "tombola_id": tombola.id,
        "quantity": data.quantity,
    }

    fiat_method = None
    if data.method == "lightning":
        wallet_id = tombola.wallet
        invoice = CreateInvoice(
            unit="sat" if not tombola.is_fiat else tombola.currency,
            amount=amount,
            memo=memo,
            extra=extra,
            expiry=SALE_EXPIRY_SECONDS,
        )
    else:
        fiat_method = "terminal" if data.method == "fiat_tap" else "checkout"
        if not tombola.fiat_enabled:
            raise _error(HTTPStatus.BAD_REQUEST, "Card payments are not enabled.")
        if fiat_method == "terminal" and not (
            tombola.fiat_provider == "stripe" and tombola.stripe_card_payments
        ):
            raise _error(HTTPStatus.BAD_REQUEST, "Tap to pay is not enabled.")
        fiat_wallet = await _owned_fiat_wallet(tombola, tombola.fiat_wallet_id)
        if not fiat_wallet:
            raise _error(
                HTTPStatus.CONFLICT,
                f"The organizer fiat wallet in {tombola.currency} is not available.",
            )
        wallet_id = fiat_wallet.id
        invoice = CreateInvoice(
            unit=tombola.currency,
            amount=amount,
            memo=memo,
            extra={**extra, "fiat_method": fiat_method},
            fiat_provider=tombola.fiat_provider,
            expiry=SALE_EXPIRY_SECONDS,
        )

    try:
        payment = await create_payment_request(wallet_id, invoice)
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning(f"tombola: could not create payment request: {exc!s}")
        raise _error(
            HTTPStatus.BAD_GATEWAY, f"Could not create the payment: {exc!s}"
        ) from exc

    sale = await create_sale(
        Sale(
            id=uuid4().hex,
            tombola_id=tombola.id,
            payment_hash=payment.payment_hash,
            wallet_id=wallet_id,
            method="lightning" if data.method == "lightning" else "fiat",
            fiat_method=fiat_method,
            quantity=data.quantity,
            currency=tombola.currency,
            amount=amount,
            amount_sat=payment.amount // 1000,
            secret=secrets.token_urlsafe(SALE_SECRET_BYTES),
        )
    )

    # The payment may have settled before the sale row existed (internal payments).
    stored = await get_standalone_payment(payment.payment_hash, incoming=True)
    if stored and stored.success:
        await fulfil_sale(stored)

    payment_request = payment.bolt11
    if fiat_method == "checkout":
        payment_request = str(payment.extra.get("fiat_payment_request") or "")
    elif fiat_method == "terminal":
        payment_request = ""
        await _send_tap_to_pay(tombola, sale, payment)

    return SaleResponse(
        payment_hash=sale.payment_hash,
        method=sale.method,
        fiat_method=fiat_method,
        quantity=sale.quantity,
        currency=sale.currency,
        amount=sale.amount,
        amount_sat=sale.amount_sat,
        payment_request=payment_request,
        secret=sale.secret or "",
    )


async def _send_tap_to_pay(tombola: Tombola, sale: Sale, payment: Payment) -> None:
    pi_id = payment.extra.get("fiat_checking_id")
    client_secret = payment.extra.get("fiat_payment_request")
    if not pi_id or not client_secret:
        raise _error(
            HTTPStatus.BAD_GATEWAY, "The card provider did not return a payment intent."
        )
    message = TapToPay(
        payment_intent_id=pi_id,
        client_secret=client_secret,
        currency=tombola.currency.lower(),
        amount=round(sale.amount * 100),
        tpos_id=tombola.id,
        payment_hash=sale.payment_hash,
    )
    await websocket_updater(tombola.id, json.dumps(message.model_dump()))


async def check_sale(sale: Sale) -> Sale:
    """Settle a pending sale if its payment has gone through."""
    if sale.status != SALE_PENDING:
        return sale
    payment = await get_standalone_payment(sale.payment_hash, incoming=True)
    if payment and payment.success:
        return await fulfil_sale(payment) or sale
    return sale


async def fulfil_sale(payment: Payment) -> Sale | None:
    """Issue tickets and move the pot share for a paid sale, exactly once."""
    async with _fulfil_lock:
        sale = await get_sale_by_hash(payment.payment_hash)
        if not sale or sale.status != SALE_PENDING:
            return sale
        if not (
            payment.success and payment.is_in and payment.wallet_id == sale.wallet_id
        ):
            return sale
        tombola = await get_tombola(sale.tombola_id)
        if not tombola:
            return sale

        # A payment that arrives after the draw gets no tickets: refund it.
        status = SALE_LATE if tombola.status == TOMBOLA_DRAWN else SALE_PAID
        if not await claim_sale(sale.id, status):
            return await get_sale_by_hash(payment.payment_hash)
        sale.status = status
        sale.paid_at = datetime.now(timezone.utc)
        sale.amount_sat = payment.amount // 1000

        if status == SALE_PAID:
            await issue_tickets(tombola, sale)
            await split_pot_share(tombola, sale)
        else:
            logger.warning(
                f"tombola: sale {sale.id} was paid after the draw; no tickets issued."
            )
        await update_sale(sale)

    await broadcast_status(sale.tombola_id)
    return sale


async def issue_tickets(tombola: Tombola, sale: Sale) -> list[str]:
    codes = [t.code for t in await get_sale_tickets(sale.id)]
    while len(codes) < sale.quantity:
        code = secrets.token_hex(TICKET_CODE_BYTES).upper()
        # The ticket number alone is announced, so it must be unique.
        if await ticket_number_exists(tombola.id, ticket_number(code)):
            continue
        await create_ticket(
            Ticket(id=uuid4().hex, tombola_id=tombola.id, sale_id=sale.id, code=code)
        )
        codes.append(code)
    return sorted(codes)


async def split_pot_share(tombola: Tombola, sale: Sale) -> None:
    """Move the pot's share of a sale into the pot wallet.

    Lightning: a real internal payment from the organizer to the pot wallet.
    Fiat: LNbits fiat wallets cannot send, so the pot fiat wallet gets a matching
    internal credit while the organizer fiat wallet keeps the full card payment.
    """
    percent = tombola.pot_percent / 100
    try:
        if sale.method == "fiat":
            share = round(sale.amount * percent, 2)
            sale.pot_amount = share
            sale.pot_sat = await _mirror_fiat_share(tombola, sale, share)
        else:
            share_sat = math.floor(sale.amount_sat * percent)
            sale.pot_sat = share_sat
            sale.pot_amount = (
                round(sale.amount * percent, 2) if tombola.is_fiat else share_sat
            )
            await _pay_lightning_share(tombola, sale, share_sat)
        sale.split_status = SPLIT_DONE
        sale.split_error = None
    except Exception as exc:
        logger.error(f"tombola: pot split for sale {sale.id} failed: {exc!s}")
        sale.split_status = SPLIT_FAILED
        sale.split_error = str(exc)[:500]


async def _pay_lightning_share(tombola: Tombola, sale: Sale, share_sat: int) -> None:
    if share_sat <= 0:
        return
    extra = {
        "tag": "tombola",
        "tombola_id": tombola.id,
        "sale_id": sale.id,
        "tombola_split": True,
    }
    invoice = await create_invoice(
        wallet_id=tombola.pot_wallet,
        amount=share_sat,
        memo=f"{tombola.name}: pot share",
        extra=extra,
        internal=True,
    )
    await pay_invoice(
        wallet_id=tombola.wallet,
        payment_request=invoice.bolt11,
        extra=extra,
        description=f"{tombola.name}: pot share",
    )


async def _mirror_fiat_share(tombola: Tombola, sale: Sale, share: float) -> int:
    if share <= 0:
        return 0
    wallet = await _owned_fiat_wallet(tombola, tombola.fiat_pot_wallet_id)
    if not wallet:
        raise ValueError(f"Pot fiat wallet in {tombola.currency} is not available.")
    payment = await create_invoice(
        wallet_id=wallet.id,
        amount=share,
        currency=tombola.currency,
        memo=f"{tombola.name}: pot share (mirrored from card sale)",
        extra={
            "tag": "tombola",
            "tombola_id": tombola.id,
            "sale_id": sale.id,
            "tombola_split": True,
            "fiat_method": "mirror",
        },
        internal=True,
    )
    payment.status = PaymentState.SUCCESS
    await update_payment(payment, new_checking_id=f"internal_{payment.checking_id}")
    task_manager.internal_invoice_queue.put_nowait(payment)
    return payment.amount // 1000


async def retry_split(tombola: Tombola, sale: Sale) -> Sale:
    async with _fulfil_lock:
        fresh = await get_sale_by_hash(sale.payment_hash)
        if not fresh or fresh.status != SALE_PAID or fresh.split_status != SPLIT_FAILED:
            raise _error(HTTPStatus.CONFLICT, "This sale has no failed split to retry.")
        await split_pot_share(tombola, fresh)
        await update_sale(fresh)
    await broadcast_status(tombola.id)
    return fresh


# ------------------------------------------------------------------- draw


def recently_pending(sales: list[Sale]) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=SALE_EXPIRY_SECONDS)
    count = 0
    for sale in sales:
        created = sale.created_at
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        if sale.status == SALE_PENDING and created > cutoff:
            count += 1
    return count


async def draw_winner(tombola: Tombola) -> Ticket:
    if tombola.status == TOMBOLA_DRAWN:
        raise _error(HTTPStatus.CONFLICT, "A winner was already drawn.")
    if tombola.status != TOMBOLA_CLOSED:
        raise _error(HTTPStatus.CONFLICT, "Conclude ticket sales before drawing.")
    tickets = await get_tickets(tombola.id)
    if not tickets:
        raise _error(HTTPStatus.CONFLICT, "No tickets were sold.")
    winner = tickets[secrets.randbelow(len(tickets))]
    if not await set_tombola_winner(tombola.id, winner.id):
        raise _error(HTTPStatus.CONFLICT, "The tombola changed; reload and try again.")
    await broadcast_status(tombola.id)
    return winner


# ----------------------------------------------------------------- printing


def ticket_print_text(tombola: Tombola, codes: list[str]) -> str:
    """Receipt text: the title, one ticket code per line, then the comment.

    Each code prints as "AB12CD 34": the ticket number, then the check characters.

    Written for the wrapper's "order_receipt" layout: blocks are separated by
    blank lines, the first (the title) is centred as a header, and everything
    prints double size.
    """
    blocks = [tombola.name, "\n".join(format_code(code) for code in codes)]
    if tombola.print_comment:
        blocks.append(tombola.print_comment)
    return "\n\n".join(blocks)


async def send_ticket_print(tombola: Tombola, sale: Sale) -> None:
    if sale.status != SALE_PAID:
        raise _error(HTTPStatus.CONFLICT, "This sale has no tickets to print.")
    codes = sorted(t.code for t in await get_sale_tickets(sale.id))
    message = ReceiptPrint(
        tpos_id=tombola.id,
        payment_hash=sale.payment_hash,
        print_text=ticket_print_text(tombola, codes),
    )
    await websocket_updater(tombola.id, json.dumps(message.model_dump()))
