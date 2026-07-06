# Parvat Bazaar — Himachal Pradesh Local Marketplace

A local-services & organic-goods marketplace for Himachal Pradesh: weavers, thangka
painters, wood carvers, organic farmers, homestays, trekking guides, drivers, and
every local trade (plumbers, electricians, makeup artists, and 50+ categories) —
all in **one unified catalog**, built with **Flask + SQLAlchemy + SQLite** on the
backend and **HTML/CSS/vanilla JS** on the front end. No paid third-party services
required to run it.

## Quickstart

```bash
pip install -r requirements.txt
python app.py
```

Visit **http://127.0.0.1:5000**

- Demo admin: `admin@marketplace.local` / `admin12345` → `/admin-secret-2026`
- The database seeds itself on first run with 7 demo vendors and ~15 listings
  spanning products, services, and hotel rooms.
- Delete `instance/marketplace.db` any time to reset to a fresh seeded state.

## Architecture

- **Unified catalog** (`models.MarketplaceItem`): products, services, and hotel
  rooms live in one table with an `item_type` flag, so a vendor's page can show
  a plumber's hourly rate next to the fittings he sells, with no join and one
  indexed query for the whole directory/list-scroll view.
- **Commission engine**: every order line splits automatically —
  `platform_fee = 12% of line_total`, `vendor_payout = the rest` — computed
  identically whether the item is a taxi ride, a shawl, or a hotel night.
- **Escrow state machine**: `PENDING → CONFIRMED → IN_PROGRESS → COMPLETED → PAID_OUT`.
  Vendor wallets are only credited when the customer marks a booking complete.
- **Featured-listing bidding**: vendors pay (simulated) per hour to boost their
  listings to the top of their category with a glowing badge.
- **Free / Pro subscription tiers**: Free is capped on monthly lead-broadcast
  matches; Pro removes the cap (simulated upgrade, no real billing).
- **Instant Quote Engine**: a customer's job post is broadcast to the top 3
  matching vendors by category, ranked by boost + rating.
- **Real-time updates**: a single Server-Sent Events channel (`/stream`) pushes
  booking-status changes to `/bookings` and SOS alerts to the admin console live.
- **Emergency SOS**: captures the browser's geolocation and logs it instantly to
  the admin Control Tower.
- **i18n**: English/Hindi dictionaries in `static/data/lang_*.json`, swapped
  client-side with no page reload or server round-trip.
- **Design system**: dark "obsidian" theme with cyber-cyan + Himalayan-gold
  accents, glassmorphic nav/cards, and a recurring mountain ridge-line motif
  used as the section divider and signature visual element.

## What's genuinely functional vs. simulated

Everything above runs for real against the SQLite database. Three things are
deliberately **stubbed and clearly labeled in the code and UI**, because making
them real requires paid/licensed third-party infrastructure that can't exist in
a sandboxed demo:

| Feature | What's real | What's stubbed |
|---|---|---|
| Payments | Full commission math, escrow ledger, wallet balances | No real money moves — a live Stripe/Razorpay `PaymentIntent`/webhook would replace the instant "confirm" step in `blueprints/cart.py` |
| Google/Facebook login | Full session/login flow, account creation | The consent screen is a mock form (`templates/oauth_mock.html`) instead of a real OAuth redirect — swap in real client IDs in `blueprints/auth.py` |
| SMS/WhatsApp OTP | Full OTP generation, expiry, and verification logic | The code is returned in the API response instead of sent by Twilio/Infobip — swap the `send_otp` stub for a real gateway call |
| Emergency SOS | Captures and logs real geolocation, live on admin dashboard | Does not dispatch to a real police/medical helpline — that requires an official integration Anthropic/this demo can't set up |

## Project layout

```
app.py                 # application factory, blueprint registration, demo seed data
models.py              # SQLAlchemy models (unified MarketplaceItem architecture)
events.py              # in-memory pub/sub powering the SSE live stream
blueprints/
  auth.py              # register / login / OTP / OAuth
  marketplace.py        # home, directory, item detail, reviews, lead broadcast
  cart.py               # cart, checkout, commission engine, escrow state machine
  vendor.py             # vendor dashboard, listings, boosts, subscriptions
  admin.py              # /admin-secret-2026 control tower + analytics API
  live.py               # SOS capture + shared SSE stream
templates/              # Jinja templates (multi-page, not a SPA)
static/css/style.css     # design system
static/js/               # cart, SOS, i18n, live-stream client logic
static/data/             # lang_en.json / lang_hi.json
```

## Notes on production-readiness

This is a fully working local/dev build. Moving to production would mean:
swapping SQLite for Postgres, running behind Gunicorn/Nginx (not the Flask dev
server), adding CSRF tokens on state-changing forms, rate-limiting the OTP and
SOS endpoints, and replacing the three stubbed integrations above with real
provider credentials.
