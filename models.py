from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

# Models read back from the DB keep plain `str` instead of Literal: lnbits.db's
# dict_to_model() calls issubclass() on every annotation, which Literal breaks.

# A ticket code is 8 hex characters. The first 6 are the ticket number, which is
# announced and shown publicly; the last 2 are a check that only the printed
# ticket and the organizer dashboard show, to confirm a prize claim.
TICKET_NUMBER_LENGTH = 6


def ticket_number(code: str) -> str:
    return code[:TICKET_NUMBER_LENGTH]


def format_code(code: str) -> str:
    """The code as printed: the ticket number, a space, the check characters."""
    return f"{code[:TICKET_NUMBER_LENGTH]} {code[TICKET_NUMBER_LENGTH:]}".strip()


TOMBOLA_OPEN = "open"
TOMBOLA_CLOSED = "closed"
TOMBOLA_DRAWN = "drawn"

SALE_PENDING = "pending"
SALE_PAID = "paid"
# Paid after the winner was drawn: no tickets are issued, the organizer refunds.
SALE_LATE = "late"

SPLIT_NONE = "none"
SPLIT_DONE = "done"
SPLIT_FAILED = "failed"

MAX_TICKETS_PER_SALE = 1000


def _now() -> datetime:
    return datetime.now(timezone.utc)


def parse_quantity_options(raw: str | None) -> list[int]:
    if not raw:
        return []
    values = set()
    for part in raw.split(","):
        part = part.strip()
        if part.isdigit() and 0 < int(part) <= MAX_TICKETS_PER_SALE:
            values.add(int(part))
    return sorted(values)


class TombolaSettings(BaseModel):
    """Fields the organizer sets, shared by create and update."""

    name: str = Field(min_length=1, max_length=100)
    description: str | None = Field(None, max_length=1000)
    print_comment: str | None = Field(None, max_length=500)
    wallet: str
    pot_wallet: str
    pot_percent: float = Field(50, ge=0, le=100)
    currency: str = "sats"
    ticket_price: float = Field(gt=0, allow_inf_nan=False)
    quantity_mode: Literal["range", "list"] = "range"
    min_tickets: int = Field(1, ge=1, le=MAX_TICKETS_PER_SALE)
    max_tickets: int = Field(10, ge=1, le=MAX_TICKETS_PER_SALE)
    quantity_options: list[int] = []
    fiat_provider: str | None = None
    stripe_card_payments: bool = False
    fiat_wallet_id: str | None = None
    fiat_pot_wallet_id: str | None = None

    @field_validator("name", "description", "print_comment")
    @classmethod
    def strip_text(cls, value: str | None) -> str | None:
        return value.strip() if isinstance(value, str) else value

    @field_validator("quantity_options")
    @classmethod
    def clean_options(cls, value: list[int]) -> list[int]:
        if any(v < 1 or v > MAX_TICKETS_PER_SALE for v in value):
            raise ValueError(
                f"Ticket bundles must be between 1 and {MAX_TICKETS_PER_SALE}."
            )
        return sorted(set(value))

    @model_validator(mode="after")
    def check_consistency(self):
        if self.wallet == self.pot_wallet:
            raise ValueError("The organizer wallet and the pot wallet must differ.")
        if self.quantity_mode == "range" and self.min_tickets > self.max_tickets:
            raise ValueError("Minimum tickets cannot exceed maximum tickets.")
        if self.quantity_mode == "list" and not self.quantity_options:
            raise ValueError("Add at least one ticket bundle (e.g. 1, 5, 10).")
        self.currency = (self.currency or "sats").strip()
        if self.currency.lower() in ("sat", "sats"):
            self.currency = "sats"
            self.fiat_provider = None
            self.stripe_card_payments = False
        if not self.fiat_provider:
            self.stripe_card_payments = False
            self.fiat_wallet_id = None
            self.fiat_pot_wallet_id = None
        elif self.fiat_wallet_id and self.fiat_wallet_id == self.fiat_pot_wallet_id:
            raise ValueError("The two fiat wallets must differ.")
        return self


class CreateTombola(TombolaSettings):
    pass


class Tombola(BaseModel):
    id: str
    wallet: str
    pot_wallet: str
    pot_percent: float
    name: str
    description: str | None = None
    print_comment: str | None = None
    currency: str
    ticket_price: float
    quantity_mode: str
    min_tickets: int
    max_tickets: int
    quantity_options: str | None = None
    fiat_provider: str | None = None
    stripe_card_payments: bool = False
    fiat_wallet_id: str | None = None
    fiat_pot_wallet_id: str | None = None
    # Public ID of the venue display; unrelated to the selling ID.
    display_id: str | None = None
    status: str = TOMBOLA_OPEN
    winner_ticket_id: str | None = None
    closed_at: datetime | None = None
    drawn_at: datetime | None = None
    created_at: datetime = Field(default_factory=_now)

    @property
    def is_fiat(self) -> bool:
        return self.currency != "sats"

    @property
    def fiat_enabled(self) -> bool:
        return bool(self.is_fiat and self.fiat_provider and self.fiat_wallet_id)

    def allowed_quantities(self) -> list[int] | None:
        """The fixed bundles, or None when any amount in [min, max] is allowed."""
        if self.quantity_mode == "list":
            return parse_quantity_options(self.quantity_options)
        return None

    def is_allowed_quantity(self, quantity: int) -> bool:
        options = self.allowed_quantities()
        if options is not None:
            return quantity in options
        return self.min_tickets <= quantity <= self.max_tickets


class TombolaStats(BaseModel):
    tickets_sold: int = 0
    sales_count: int = 0
    pending_count: int = 0
    late_count: int = 0
    split_failed_count: int = 0
    # Gross takings and pot share in the tombola's currency (sats or fiat).
    total_amount: float = 0
    pot_amount: float = 0
    total_sat: int = 0
    pot_sat: int = 0


class Ticket(BaseModel):
    id: str
    tombola_id: str
    sale_id: str
    code: str
    created_at: datetime = Field(default_factory=_now)


class Winner(BaseModel):
    code: str
    sale_id: str
    drawn_at: datetime | None = None


class TombolaWithStats(Tombola):
    stats: TombolaStats = TombolaStats()
    winner: Winner | None = None


class TombolaPublic(BaseModel):
    """What the device page may see: no wallet ids."""

    id: str
    name: str
    description: str | None = None
    print_comment: str | None = None
    currency: str
    ticket_price: float
    pot_percent: float
    quantity_mode: str
    min_tickets: int
    max_tickets: int
    quantity_options: list[int]
    fiat_enabled: bool
    stripe_card_payments: bool
    status: str
    tickets_sold: int = 0
    # Value of all tickets sold, Lightning and card alike, in the tombola's currency.
    total_amount: float = 0
    # The winner's share of total_amount (pot_percent of it).
    pot_amount: float = 0
    winner_code: str | None = None


class DisplayView(BaseModel):
    """All the venue display may see: no selling ID, wallets or ticket codes."""

    display_id: str
    name: str
    currency: str
    tickets_sold: int = 0
    # Value of all tickets sold, in the tombola's currency.
    total_amount: float = 0
    status: str = TOMBOLA_OPEN
    # Only the ticket number: the check characters confirm a claim.
    winner_code: str | None = None


class Sale(BaseModel):
    id: str
    tombola_id: str
    payment_hash: str
    wallet_id: str
    method: str  # "lightning" | "fiat"
    fiat_method: str | None = None  # "checkout" | "terminal"
    quantity: int
    currency: str
    amount: float
    amount_sat: int = 0
    pot_amount: float = 0
    pot_sat: int = 0
    status: str = SALE_PENDING
    split_status: str = SPLIT_NONE
    split_error: str | None = None
    # Handed only to the device that started the sale; needed to see the full
    # ticket codes (with check characters) and to print them.
    secret: str | None = None
    created_at: datetime = Field(default_factory=_now)
    paid_at: datetime | None = None


class SaleWithTickets(Sale):
    tickets: list[str] = []


class CreateSale(BaseModel):
    quantity: int = Field(ge=1, le=MAX_TICKETS_PER_SALE)
    method: Literal["lightning", "fiat", "fiat_tap"] = "lightning"


class SaleResponse(BaseModel):
    """Returned to the device when it starts a sale."""

    payment_hash: str
    method: str
    fiat_method: str | None = None
    quantity: int
    currency: str
    amount: float
    amount_sat: int
    # bolt11 for Lightning, a checkout URL for fiat QR, empty for tap-to-pay.
    payment_request: str
    # Keep this on the device: it unlocks the full ticket codes and printing.
    secret: str


class SaleStatus(BaseModel):
    payment_hash: str
    status: str
    quantity: int
    currency: str
    amount: float
    # Ticket numbers (first 6 characters), safe to show on screen.
    tickets: list[str] = []
    # Full 8-character codes, only when the sale's secret was given.
    codes: list[str] = []


class PrintRequest(BaseModel):
    secret: str = Field(max_length=100)


class TapToPay(BaseModel):
    """Websocket message the TPoS wrapper turns into a tap-to-pay prompt."""

    payment_intent_id: str
    client_secret: str
    currency: str
    amount: int
    tpos_id: str
    payment_hash: str


class ReceiptPrint(BaseModel):
    """Websocket message the TPoS wrapper prints on its receipt printer."""

    type: str = "receipt_print"
    tpos_id: str
    payment_hash: str
    receipt_type: str = "order_receipt"
    print_text: str
