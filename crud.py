from datetime import datetime, timezone

from lnbits.db import Database
from lnbits.helpers import urlsafe_short_hash

from .models import (
    SALE_LATE,
    SALE_PAID,
    SALE_PENDING,
    SPLIT_FAILED,
    TICKET_NUMBER_LENGTH,
    TOMBOLA_CLOSED,
    TOMBOLA_DRAWN,
    CreateTombola,
    Sale,
    Ticket,
    Tombola,
    TombolaStats,
)

db = Database("ext_tombola")


def _settings_to_columns(data: CreateTombola) -> dict:
    values = data.model_dump(exclude={"quantity_options"})
    values["quantity_options"] = ",".join(str(q) for q in data.quantity_options)
    return values


# ---------------------------------------------------------------- tombolas


async def create_tombola(data: CreateTombola) -> Tombola:
    tombola = Tombola(
        id=urlsafe_short_hash()[:22],
        display_id=urlsafe_short_hash()[:22],
        **_settings_to_columns(data),
    )
    await db.insert("tombola.tombolas", tombola)
    return tombola


async def get_tombola(tombola_id: str) -> Tombola | None:
    return await db.fetchone(
        "SELECT * FROM tombola.tombolas WHERE id = :id",
        {"id": tombola_id},
        Tombola,
    )


async def get_tombola_by_display_id(display_id: str) -> Tombola | None:
    return await db.fetchone(
        "SELECT * FROM tombola.tombolas WHERE display_id = :display_id",
        {"display_id": display_id},
        Tombola,
    )


async def get_tombolas(wallet_ids: list[str]) -> list[Tombola]:
    if not wallet_ids:
        return []
    placeholders = ",".join(f":w{i}" for i in range(len(wallet_ids)))
    values = {f"w{i}": w for i, w in enumerate(wallet_ids)}
    return await db.fetchall(
        f"SELECT * FROM tombola.tombolas WHERE wallet IN ({placeholders}) "
        "ORDER BY created_at DESC",
        values,
        Tombola,
    )


async def update_tombola_settings(tombola: Tombola, data: CreateTombola) -> Tombola:
    for key, value in _settings_to_columns(data).items():
        setattr(tombola, key, value)
    await db.update("tombola.tombolas", tombola)
    return tombola


async def set_tombola_status(tombola_id: str, from_status: str, to_status: str) -> bool:
    """Move a tombola between states; False if it was not in from_status."""
    now = datetime.now(timezone.utc)
    closed_at = now if to_status == TOMBOLA_CLOSED else None
    result = await db.execute(
        """
        UPDATE tombola.tombolas SET status = :to_status, closed_at = :closed_at
        WHERE id = :id AND status = :from_status
        """,
        {
            "id": tombola_id,
            "from_status": from_status,
            "to_status": to_status,
            "closed_at": closed_at,
        },
    )
    return result.rowcount == 1


async def set_tombola_winner(tombola_id: str, ticket_id: str) -> bool:
    result = await db.execute(
        """
        UPDATE tombola.tombolas
        SET status = :drawn, winner_ticket_id = :ticket_id, drawn_at = :now
        WHERE id = :id AND status = :closed
        """,
        {
            "id": tombola_id,
            "ticket_id": ticket_id,
            "now": datetime.now(timezone.utc),
            "drawn": TOMBOLA_DRAWN,
            "closed": TOMBOLA_CLOSED,
        },
    )
    return result.rowcount == 1


async def delete_tombola(tombola_id: str) -> None:
    async with db.connect() as conn:
        await conn.execute(
            "DELETE FROM tombola.tickets WHERE tombola_id = :id", {"id": tombola_id}
        )
        await conn.execute(
            "DELETE FROM tombola.sales WHERE tombola_id = :id", {"id": tombola_id}
        )
        await conn.execute(
            "DELETE FROM tombola.tombolas WHERE id = :id", {"id": tombola_id}
        )


async def get_tombola_stats(tombola_id: str) -> TombolaStats:
    row: dict | None = await db.fetchone(
        f"""
        SELECT
            COUNT(CASE WHEN status = '{SALE_PAID}' THEN 1 END) AS sales_count,
            COUNT(CASE WHEN status = '{SALE_PENDING}' THEN 1 END) AS pending_count,
            COUNT(CASE WHEN status = '{SALE_LATE}' THEN 1 END) AS late_count,
            COUNT(CASE WHEN split_status = '{SPLIT_FAILED}' THEN 1 END)
                AS split_failed_count,
            COALESCE(SUM(CASE WHEN status = '{SALE_PAID}' THEN quantity END), 0)
                AS tickets_sold,
            COALESCE(SUM(CASE WHEN status = '{SALE_PAID}' THEN amount END), 0)
                AS total_amount,
            COALESCE(SUM(CASE WHEN status = '{SALE_PAID}' THEN pot_amount END), 0)
                AS pot_amount,
            COALESCE(SUM(CASE WHEN status = '{SALE_PAID}' THEN amount_sat END), 0)
                AS total_sat,
            COALESCE(SUM(CASE WHEN status = '{SALE_PAID}' THEN pot_sat END), 0)
                AS pot_sat
        FROM tombola.sales WHERE tombola_id = :id
        """,  # only module constants are interpolated above
        {"id": tombola_id},
    )
    return TombolaStats(**dict(row)) if row else TombolaStats()


# ------------------------------------------------------------------- sales


async def create_sale(sale: Sale) -> Sale:
    await db.insert("tombola.sales", sale)
    return sale


async def get_sale_by_hash(payment_hash: str) -> Sale | None:
    return await db.fetchone(
        "SELECT * FROM tombola.sales WHERE payment_hash = :hash",
        {"hash": payment_hash},
        Sale,
    )


async def get_sales(tombola_id: str) -> list[Sale]:
    return await db.fetchall(
        "SELECT * FROM tombola.sales WHERE tombola_id = :id "
        "AND status != :pending ORDER BY created_at DESC",
        {"id": tombola_id, "pending": SALE_PENDING},
        Sale,
    )


async def get_pending_sales(tombola_id: str) -> list[Sale]:
    return await db.fetchall(
        "SELECT * FROM tombola.sales WHERE tombola_id = :id AND status = :pending",
        {"id": tombola_id, "pending": SALE_PENDING},
        Sale,
    )


async def claim_sale(sale_id: str, to_status: str) -> bool:
    """Mark a pending sale paid (or late) exactly once."""
    result = await db.execute(
        """
        UPDATE tombola.sales SET status = :to_status, paid_at = :now
        WHERE id = :id AND status = :pending
        """,
        {
            "id": sale_id,
            "to_status": to_status,
            "now": datetime.now(timezone.utc),
            "pending": SALE_PENDING,
        },
    )
    return result.rowcount == 1


async def update_sale(sale: Sale) -> Sale:
    await db.update("tombola.sales", sale)
    return sale


# ----------------------------------------------------------------- tickets


async def create_ticket(ticket: Ticket) -> None:
    await db.insert("tombola.tickets", ticket)


async def get_sale_tickets(sale_id: str) -> list[Ticket]:
    return await db.fetchall(
        "SELECT * FROM tombola.tickets WHERE sale_id = :id ORDER BY code",
        {"id": sale_id},
        Ticket,
    )


async def get_tickets(tombola_id: str) -> list[Ticket]:
    return await db.fetchall(
        "SELECT * FROM tombola.tickets WHERE tombola_id = :id ORDER BY id",
        {"id": tombola_id},
        Ticket,
    )


async def get_ticket(ticket_id: str) -> Ticket | None:
    return await db.fetchone(
        "SELECT * FROM tombola.tickets WHERE id = :id", {"id": ticket_id}, Ticket
    )


async def ticket_number_exists(tombola_id: str, number: str) -> bool:
    """Whether a ticket of this tombola already starts with this ticket number."""
    row: dict | None = await db.fetchone(
        f"""
        SELECT id FROM tombola.tickets
        WHERE tombola_id = :tid AND SUBSTR(code, 1, {TICKET_NUMBER_LENGTH}) = :number
        """,  # only a module constant is interpolated
        {"tid": tombola_id, "number": number},
    )
    return row is not None
