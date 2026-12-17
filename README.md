# Tombola: 50/50 raffle for LNbits

Sell raffle tickets with Lightning or card, then draw a winner. Every sale is
split between the organizer and a prize pot, and the winner takes the pot.

Tombola works like the [TPoS](https://github.com/lnbits/tpos) extension: a
public selling screen runs on any device, and the
[TPoS Stripe tap-to-pay wrapper](https://github.com/lnbits/TPoS-Stripe-Tap-to-Pay-Wrapper-Stripev5)
adds card taps and receipt printing to it.

## How it works

1. **Create a tombola** with:
   - an **organizer wallet**, which receives ticket payments and keeps the
     organizer's share
   - a **prize pot wallet**, which receives the pot share of every sale
   - the **pot share** (50% by default; any value from 0 to 100%)
   - the **ticket price**, in sats or a fiat currency
   - **tickets per sale**: either any number from a minimum to a maximum, or
     fixed bundles such as 1, 5 and 10
   - optional **card payments**: a fiat provider (e.g. Stripe) and two fiat
     wallets in the ticket currency, one for the organizer and one for the pot
2. **Open the selling screen** at `/tombola/<id>` (the QR icon in the
   dashboard), or pair the TPoS wrapper app.
3. **Sell**: choose how many tickets, then the payment method. Lightning shows
   an invoice QR. A card sale asks for a tap on the wrapper device, or shows a
   card checkout QR.
4. Once the payment settles, each ticket gets a random 8-character **hex
   code**, printed as `D0C610 2C`. The first six characters are the **ticket
   number**, unique within the tombola. The last two are **check characters**.
   The selling screen shows only the ticket numbers; the printed ticket carries
   the full code (receipt printer in the wrapper, or the browser's print dialog).
5. **Conclude** the tombola in the dashboard when sales end. The selling
   screen stops selling right away. Until a winner is drawn, you can reopen
   sales.
6. **Draw** the winner. The draw picks uniformly from all tickets with a
   cryptographically secure RNG. The dashboard and the selling screen then
   show the winning ticket number and the pot.
7. **Pay out** only against the full code. Public pages and the public API show
   only the winning ticket number. The dashboard also shows its two check
   characters. Someone who prints a fake ticket from the announced number has a
   1-in-256 chance of guessing them, so check them before paying.

**Venue display:** `/tombola/display/<display-id>` (the screen icon in the
dashboard) shows only the current pot (the value of all tickets sold) and the
number of tickets sold. Once the winner is drawn it also shows the winning
ticket number: the first six characters only, never the check characters. It
uses large type and no LNbits toolbar, for a TV or monitor at the event. It
updates live as tickets are paid and when sales close or the winner is drawn,
and refreshes every 30 seconds in case a proxy blocks the websocket. Over HTTPS
it also stops the screen from going to sleep.

The display has its own ID, so you can show or share its link freely.

**Keep the selling link private.** Anyone with the selling ID (the
`/tombola/<id>` link or the pairing QR) can start sales on it. They can also
use LNbits' unauthenticated websocket API on that ID: print text on the
wrapper's printer, prompt its card reader, and read every ticket printout,
check characters included.

### Splitting each sale

- **Lightning sales** are paid into the organizer wallet. The pot share then
  moves to the pot wallet as an internal Lightning payment.
- **Card sales**: LNbits fiat wallets can receive but not send. So the card
  payment is recorded in full in the organizer fiat wallet, and the pot fiat
  wallet gets a matching internal credit ("mirror") for the pot share. The
  organizer fiat wallet therefore shows **gross** card takings: the pot share
  appears in both fiat wallets, so don't add the two balances together.
- If a pot transfer fails (for example, outgoing payments are disabled on the
  server), the sale is flagged in the dashboard with a **Retry** button.

### Edge cases

- A sale started before you conclude still gets its tickets if it's paid
  before the draw. When you draw, the dashboard warns if payments started in
  the last 15 minutes are still unpaid.
- A payment that arrives **after** the draw gets no tickets. It's marked
  "paid after draw: refund" in the dashboard.
- Unpaid invoices and checkouts expire after 15 minutes.

## Pairing the TPoS wrapper

In the dashboard, click the QR icon and turn on **Pair with the TPoS wrapper
Android app**. For tap-to-pay cards, also enter the Stripe Terminal location ID
and click **Generate ACL token**. This creates a token restricted to
`/api/v1/fiat`, the same scheme TPoS uses. Then scan the code from the wrapper
app.

The pairing link looks like
`https://<host>/tombola/<id>?wrapper=true&pos=<location>&auth=<token>`. Tombola
reuses the wrapper's existing protocol without changes:

| What | Channel | Message |
| --- | --- | --- |
| Card tap | websocket `/api/v1/ws/<tombola id>` | `{payment_intent_id, client_secret, currency, amount, tpos_id, payment_hash}` |
| Ticket print | same websocket | `{"type": "receipt_print", "receipt_type": "order_receipt", "print_text": …}` |
| Stripe reader token | `POST /api/v1/fiat/stripe/connection_token` | ACL bearer token from the pairing link |

> **Note:** current wrapper releases only accept pairing links whose path
> starts with `/tpos/`, and always open `/tpos/<id>`. Pairing Tombola needs a
> wrapper build that also accepts `/tombola/<id>` and opens that path. The rest
> of the protocol is unchanged. Without the wrapper, the selling screen works in
> any browser with Lightning (and card checkout QR) payments, and **Print** uses
> the browser's print dialog.
>
> TPoS serves `/.well-known/assetlinks.json` for the wrapper's trusted web
> activity. Tombola doesn't register the same redirect, because LNbits refuses
> two extensions mapping one path. Install TPoS as well if you want the wrapper
> to run without the browser URL bar.

## API

Organizer endpoints use the organizer wallet's keys: invoice key to read,
admin key to change.

| Method | Path | |
| --- | --- | --- |
| GET | `/tombola/api/v1/tombolas?all_wallets=true` | list, with stats and winner |
| POST | `/tombola/api/v1/tombolas` | create |
| GET / PUT / DELETE | `/tombola/api/v1/tombolas/{id}` | read / edit / delete |
| POST | `/tombola/api/v1/tombolas/{id}/conclude` | stop sales |
| POST | `/tombola/api/v1/tombolas/{id}/reopen` | resume sales (before the draw) |
| POST | `/tombola/api/v1/tombolas/{id}/draw` | draw the winner |
| GET | `/tombola/api/v1/tombolas/{id}/sales` | paid sales with their ticket codes |
| POST | `/tombola/api/v1/tombolas/{id}/sales/{payment_hash}/split` | retry a failed pot transfer |
| POST | `/tombola/api/v1/tombolas/{id}/wrapper-token` | ACL token for the wrapper |

Selling-screen endpoints are public, like the TPoS terminal:

| Method | Path | |
| --- | --- | --- |
| GET | `/tombola/api/v1/tombolas/{id}/public` | name, price, bundles, status, pot |
| POST | `/tombola/api/v1/tombolas/{id}/sales` | `{quantity, method: lightning \| fiat \| fiat_tap}` |
| GET | `/tombola/api/v1/tombolas/{id}/sales/{payment_hash}` | status and ticket numbers; full codes with `?secret=` |
| POST | `/tombola/api/v1/tombolas/{id}/sales/{payment_hash}/print` | send the tickets to the wrapper's printer; body `{"secret": …}` |

Starting a sale returns a `secret`. Only the device that started the sale gets
it, and it's needed to see the full codes or print them. A payment hash, which
anyone can read from a Lightning QR, reveals only the ticket numbers.
