import secrets
from datetime import datetime, timezone
from http import HTTPStatus
from time import time
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from lnbits.core.crud import get_account, get_user
from lnbits.core.crud.users import (
    get_user_access_control_lists,
    update_user_access_control_list,
)
from lnbits.core.models import SimpleStatus, WalletTypeInfo
from lnbits.core.models.misc import SimpleItem
from lnbits.core.models.users import (
    AccessControlList,
    AccessTokenPayload,
    EndpointAccess,
)
from lnbits.decorators import require_admin_key, require_invoice_key
from lnbits.helpers import create_access_token, get_api_routes

from .crud import (
    create_tombola,
    delete_tombola,
    get_sale_by_hash,
    get_sale_tickets,
    get_sales,
    get_tombola,
    get_tombola_by_display_id,
    get_tombolas,
    set_tombola_status,
    update_tombola_settings,
)
from .models import (
    SALE_PAID,
    TOMBOLA_CLOSED,
    TOMBOLA_DRAWN,
    TOMBOLA_OPEN,
    CreateSale,
    CreateTombola,
    DisplayView,
    PrintRequest,
    Sale,
    SaleResponse,
    SaleStatus,
    SaleWithTickets,
    Tombola,
    TombolaPublic,
    TombolaWithStats,
    ticket_number,
)
from .services import (
    broadcast_status,
    check_sale,
    display_view,
    draw_winner,
    public_view,
    retry_split,
    send_ticket_print,
    start_sale,
    validate_tombola_wallets,
    with_stats,
)

tombola_api_router = APIRouter(prefix="/api/v1")


async def _tombola_for_key(tombola_id: str, key_info: WalletTypeInfo) -> Tombola:
    tombola = await get_tombola(tombola_id)
    if not tombola:
        raise HTTPException(HTTPStatus.NOT_FOUND, "Tombola does not exist.")
    if tombola.wallet != key_info.wallet.id:
        raise HTTPException(HTTPStatus.FORBIDDEN, "Not your tombola.")
    return tombola


async def _public_tombola(tombola_id: str) -> Tombola:
    tombola = await get_tombola(tombola_id)
    if not tombola:
        raise HTTPException(HTTPStatus.NOT_FOUND, "Tombola does not exist.")
    return tombola


async def _sale_for_tombola(tombola: Tombola, payment_hash: str) -> Sale:
    sale = await get_sale_by_hash(payment_hash)
    if not sale or sale.tombola_id != tombola.id:
        raise HTTPException(HTTPStatus.NOT_FOUND, "Sale does not exist.")
    return sale


def _has_sale_secret(sale: Sale, secret: str | None) -> bool:
    return bool(sale.secret and secret and secrets.compare_digest(sale.secret, secret))


# ------------------------------------------------------------ organizer API


@tombola_api_router.get("/tombolas")
async def api_list_tombolas(
    key_info: WalletTypeInfo = Depends(require_invoice_key),
    all_wallets: bool = Query(False),
) -> list[TombolaWithStats]:
    wallet_ids = [key_info.wallet.id]
    if all_wallets:
        user = await get_user(key_info.wallet.user)
        wallet_ids = user.wallet_ids if user else []
    return [await with_stats(t) for t in await get_tombolas(wallet_ids)]


@tombola_api_router.post("/tombolas", status_code=HTTPStatus.CREATED)
async def api_create_tombola(
    data: CreateTombola, key_info: WalletTypeInfo = Depends(require_admin_key)
) -> TombolaWithStats:
    if data.wallet != key_info.wallet.id:
        raise HTTPException(
            HTTPStatus.FORBIDDEN, "Use the organizer wallet's admin key."
        )
    await validate_tombola_wallets(key_info.wallet.user, data)
    return await with_stats(await create_tombola(data))


@tombola_api_router.get("/tombolas/{tombola_id}")
async def api_get_tombola(
    tombola_id: str, key_info: WalletTypeInfo = Depends(require_invoice_key)
) -> TombolaWithStats:
    return await with_stats(await _tombola_for_key(tombola_id, key_info))


@tombola_api_router.put("/tombolas/{tombola_id}")
async def api_update_tombola(
    tombola_id: str,
    data: CreateTombola,
    key_info: WalletTypeInfo = Depends(require_admin_key),
) -> TombolaWithStats:
    tombola = await _tombola_for_key(tombola_id, key_info)
    if tombola.status == TOMBOLA_DRAWN:
        raise HTTPException(HTTPStatus.CONFLICT, "A drawn tombola cannot be edited.")
    await validate_tombola_wallets(key_info.wallet.user, data)
    tombola = await update_tombola_settings(tombola, data)
    await broadcast_status(tombola.id)
    return await with_stats(tombola)


@tombola_api_router.delete("/tombolas/{tombola_id}")
async def api_delete_tombola(
    tombola_id: str, key_info: WalletTypeInfo = Depends(require_admin_key)
) -> SimpleStatus:
    tombola = await _tombola_for_key(tombola_id, key_info)
    await delete_tombola(tombola.id)
    return SimpleStatus(success=True, message="Tombola deleted.")


@tombola_api_router.post("/tombolas/{tombola_id}/conclude")
async def api_conclude_tombola(
    tombola_id: str, key_info: WalletTypeInfo = Depends(require_admin_key)
) -> TombolaWithStats:
    tombola = await _tombola_for_key(tombola_id, key_info)
    if not await set_tombola_status(tombola.id, TOMBOLA_OPEN, TOMBOLA_CLOSED):
        raise HTTPException(HTTPStatus.CONFLICT, "Ticket sales are not open.")
    await broadcast_status(tombola.id)
    return await with_stats(await _tombola_for_key(tombola_id, key_info))


@tombola_api_router.post("/tombolas/{tombola_id}/reopen")
async def api_reopen_tombola(
    tombola_id: str, key_info: WalletTypeInfo = Depends(require_admin_key)
) -> TombolaWithStats:
    tombola = await _tombola_for_key(tombola_id, key_info)
    if not await set_tombola_status(tombola.id, TOMBOLA_CLOSED, TOMBOLA_OPEN):
        raise HTTPException(
            HTTPStatus.CONFLICT, "Only concluded, undrawn tombolas can reopen."
        )
    await broadcast_status(tombola.id)
    return await with_stats(await _tombola_for_key(tombola_id, key_info))


@tombola_api_router.post("/tombolas/{tombola_id}/draw")
async def api_draw_tombola(
    tombola_id: str, key_info: WalletTypeInfo = Depends(require_admin_key)
) -> TombolaWithStats:
    tombola = await _tombola_for_key(tombola_id, key_info)
    await draw_winner(tombola)
    return await with_stats(await _tombola_for_key(tombola_id, key_info))


@tombola_api_router.get("/tombolas/{tombola_id}/sales")
async def api_list_sales(
    tombola_id: str, key_info: WalletTypeInfo = Depends(require_invoice_key)
) -> list[SaleWithTickets]:
    tombola = await _tombola_for_key(tombola_id, key_info)
    result = []
    for sale in await get_sales(tombola.id):
        tickets = [t.code for t in await get_sale_tickets(sale.id)]
        result.append(SaleWithTickets(**sale.model_dump(), tickets=tickets))
    return result


@tombola_api_router.post("/tombolas/{tombola_id}/sales/{payment_hash}/split")
async def api_retry_split(
    tombola_id: str,
    payment_hash: str,
    key_info: WalletTypeInfo = Depends(require_admin_key),
) -> Sale:
    tombola = await _tombola_for_key(tombola_id, key_info)
    sale = await _sale_for_tombola(tombola, payment_hash)
    return await retry_split(tombola, sale)


def _two_year_token_expiry_minutes() -> int:
    now = datetime.now(timezone.utc)
    try:
        expires_at = now.replace(year=now.year + 2)
    except ValueError:
        expires_at = now.replace(year=now.year + 2, month=2, day=28)
    return max(1, int((expires_at - now).total_seconds() // 60))


@tombola_api_router.post("/tombolas/{tombola_id}/wrapper-token")
async def api_create_wrapper_token(
    tombola_id: str,
    request: Request,
    key_info: WalletTypeInfo = Depends(require_admin_key),
):
    """An ACL token limited to /api/v1/fiat, for the wrapper's Stripe terminal.

    Same scheme as TPoS: the wrapper calls the fiat connection-token endpoint
    with it; it grants nothing else.
    """
    tombola = await _tombola_for_key(tombola_id, key_info)
    account = await get_account(key_info.wallet.user)
    if not account or not account.username:
        raise HTTPException(
            HTTPStatus.BAD_REQUEST,
            "A username is required to create a wrapper ACL token.",
        )

    user_acls = await get_user_access_control_lists(account.id)
    acl_name = "Tombola Wrapper Fiat"
    acl = next((a for a in user_acls.access_control_list if a.name == acl_name), None)
    endpoints = []
    for path, name in get_api_routes(request.app.router.routes).items():
        is_fiat = path.startswith("/api/v1/fiat")
        endpoints.append(
            EndpointAccess(path=path, name=name, read=is_fiat, write=is_fiat)
        )
    endpoints.sort(key=lambda e: e.name.lower())

    if acl:
        acl.endpoints = endpoints
    else:
        acl = AccessControlList(
            id=uuid4().hex, name=acl_name, endpoints=endpoints, token_id_list=[]
        )
        user_acls.access_control_list.append(acl)
        user_acls.access_control_list.sort(key=lambda a: a.name.lower())

    expire_minutes = _two_year_token_expiry_minutes()
    api_token_id = uuid4().hex
    payload = AccessTokenPayload(
        sub=account.username, api_token_id=api_token_id, auth_time=int(time())
    )
    api_token = create_access_token(
        data=payload.model_dump(), token_expire_minutes=expire_minutes
    )
    acl.token_id_list.append(
        SimpleItem(id=api_token_id, name=f"Tombola Wrapper {tombola.id}")
    )
    await update_user_access_control_list(user_acls)
    return {"auth": api_token, "expiration_time_minutes": expire_minutes}


# --------------------------------------------------------------- device API
# Unauthenticated, like the TPoS terminal: anyone with the link can sell tickets.


@tombola_api_router.get("/display/{display_id}")
async def api_display(display_id: str) -> DisplayView:
    """The venue display's figures. Needs only the display ID."""
    tombola = await get_tombola_by_display_id(display_id)
    if not tombola:
        raise HTTPException(HTTPStatus.NOT_FOUND, "Display does not exist.")
    return await display_view(tombola)


@tombola_api_router.get("/tombolas/{tombola_id}/public")
async def api_public_tombola(tombola_id: str) -> TombolaPublic:
    return await public_view(await _public_tombola(tombola_id))


@tombola_api_router.post("/tombolas/{tombola_id}/sales", status_code=HTTPStatus.CREATED)
async def api_create_sale(tombola_id: str, data: CreateSale) -> SaleResponse:
    return await start_sale(await _public_tombola(tombola_id), data)


@tombola_api_router.get("/tombolas/{tombola_id}/sales/{payment_hash}")
async def api_sale_status(
    tombola_id: str,
    payment_hash: str,
    secret: str | None = Query(None, max_length=100),
) -> SaleStatus:
    """Anyone with the payment hash sees ticket numbers; the full codes need the
    sale's secret, which only the device that started the sale has."""
    tombola = await _public_tombola(tombola_id)
    sale = await check_sale(await _sale_for_tombola(tombola, payment_hash))
    codes = []
    if sale.status == SALE_PAID:
        codes = [t.code for t in await get_sale_tickets(sale.id)]
    return SaleStatus(
        payment_hash=sale.payment_hash,
        status=sale.status,
        quantity=sale.quantity,
        currency=sale.currency,
        amount=sale.amount,
        tickets=[ticket_number(code) for code in codes],
        codes=codes if _has_sale_secret(sale, secret) else [],
    )


@tombola_api_router.post("/tombolas/{tombola_id}/sales/{payment_hash}/print")
async def api_print_sale(
    tombola_id: str, payment_hash: str, data: PrintRequest
) -> SimpleStatus:
    tombola = await _public_tombola(tombola_id)
    sale = await _sale_for_tombola(tombola, payment_hash)
    if not _has_sale_secret(sale, data.secret):
        raise HTTPException(HTTPStatus.FORBIDDEN, "Only the selling device can print.")
    sale = await check_sale(sale)
    await send_ticket_print(tombola, sale)
    return SimpleStatus(success=True, message="Print request sent.")
