from lnbits.core.models import Payment
from loguru import logger

from .services import fulfil_sale


async def on_invoice_paid(payment: Payment) -> None:
    extra = payment.extra or {}
    if extra.get("tag") != "tombola" or extra.get("tombola_split"):
        return
    try:
        await fulfil_sale(payment)
    except Exception as exc:
        logger.exception(f"tombola: could not fulfil {payment.payment_hash}: {exc!s}")
