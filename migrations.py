from lnbits.db import Connection
from lnbits.helpers import urlsafe_short_hash


async def m001_initial(db: Connection):
    """Tombolas, their sales (one per payment) and the tickets each sale issued."""
    await db.execute(f"""
        CREATE TABLE tombola.tombolas (
            id TEXT PRIMARY KEY,
            wallet TEXT NOT NULL,
            pot_wallet TEXT NOT NULL,
            pot_percent DOUBLE PRECISION NOT NULL DEFAULT 50,
            name TEXT NOT NULL,
            description TEXT,
            currency TEXT NOT NULL DEFAULT 'sats',
            ticket_price DOUBLE PRECISION NOT NULL,
            quantity_mode TEXT NOT NULL DEFAULT 'range',
            min_tickets INTEGER NOT NULL DEFAULT 1,
            max_tickets INTEGER NOT NULL DEFAULT 10,
            quantity_options TEXT,
            fiat_provider TEXT,
            stripe_card_payments BOOLEAN NOT NULL DEFAULT FALSE,
            fiat_wallet_id TEXT,
            fiat_pot_wallet_id TEXT,
            status TEXT NOT NULL DEFAULT 'open',
            winner_ticket_id TEXT,
            closed_at TIMESTAMP,
            drawn_at TIMESTAMP,
            created_at TIMESTAMP DEFAULT {db.timestamp_column_default}
        );
    """)
    await db.execute(f"""
        CREATE TABLE tombola.sales (
            id TEXT PRIMARY KEY,
            tombola_id TEXT NOT NULL,
            payment_hash TEXT NOT NULL UNIQUE,
            wallet_id TEXT NOT NULL,
            method TEXT NOT NULL,
            fiat_method TEXT,
            quantity INTEGER NOT NULL,
            currency TEXT NOT NULL,
            amount DOUBLE PRECISION NOT NULL,
            amount_sat {db.big_int} NOT NULL DEFAULT 0,
            pot_amount DOUBLE PRECISION NOT NULL DEFAULT 0,
            pot_sat {db.big_int} NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'pending',
            split_status TEXT NOT NULL DEFAULT 'none',
            split_error TEXT,
            created_at TIMESTAMP DEFAULT {db.timestamp_column_default},
            paid_at TIMESTAMP
        );
    """)
    await db.execute(f"""
        CREATE TABLE tombola.tickets (
            id TEXT PRIMARY KEY,
            tombola_id TEXT NOT NULL,
            sale_id TEXT NOT NULL,
            code TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT {db.timestamp_column_default},
            UNIQUE (tombola_id, code)
        );
    """)


async def m002_print_comment(db: Connection):
    """A line the organizer adds under the ticket codes on every printout."""
    await db.execute("ALTER TABLE tombola.tombolas ADD COLUMN print_comment TEXT;")


async def m003_sale_secret(db: Connection):
    """A per-sale secret, known only to the device that started the sale."""
    await db.execute("ALTER TABLE tombola.sales ADD COLUMN secret TEXT;")


async def m004_display_id(db: Connection):
    """A separate public ID for the venue display, so showing the display never
    reveals the selling ID (which is also the wrapper's websocket channel)."""
    await db.execute("ALTER TABLE tombola.tombolas ADD COLUMN display_id TEXT;")
    rows: list[dict] = await db.fetchall("SELECT id FROM tombola.tombolas")
    for row in rows:
        await db.execute(
            "UPDATE tombola.tombolas SET display_id = :display_id WHERE id = :id",
            {"display_id": urlsafe_short_hash()[:22], "id": row["id"]},
        )
