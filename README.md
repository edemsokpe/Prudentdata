# PrudentData

PrudentData is a Ghana data-bundle storefront built with a static HTML/CSS/JavaScript frontend, Python FastAPI backend, PostgreSQL, Paystack Hosted Checkout, and the Qwiktop reseller API.

## Project layout

- `backend/` — FastAPI API, database models, Paystack and Qwiktop integrations.
- `frontend/` — customer website, order tracking, and admin dashboard.
- `render.yaml` — Render Blueprint for one combined FastAPI web service and PostgreSQL database.

## Important safety defaults

- `DELIVERY_LIVE=false` is intentional. Orders are not sent to Qwiktop while this is false.
- No sample or invented bundles are seeded. Add only plans returned by your own Qwiktop API key.
- A supplier `pending` or `processing` reply is never shown as delivered.
- Uncertain supplier outcomes are checked by the saved Qwiktop transaction reference; the app does not blindly create a second order.
- Refund requests are labelled `refund_pending` after Paystack accepts the request. This does not claim the money has settled back to the customer.
- Never commit `.env` or paste API secrets into source code, screenshots, or chat.

## Local development

Use Python 3.12 or newer and PostgreSQL.

1. Create a virtual environment in `backend/`.
2. Install dependencies: `pip install -r requirements.txt`.
3. Copy `backend/.env.example` to `backend/.env` and enter local values.
4. Start PostgreSQL and set `DATABASE_URL` to its connection string.
5. Run the API from the `backend/` directory:

   ```bash
   uvicorn main:app --reload --port 8000
   ```

6. Serve `frontend/` on `http://localhost:5500` using a local static server.
7. Open `http://localhost:8000/docs` to inspect the API and `http://localhost:8000/health` for the health check.

The application loads `backend/.env` for local development. Render injects dashboard environment variables and does not need a deployed `.env` file.

## Render deployment

The Blueprint defines one FastAPI web service that serves both the backend API and the static frontend, plus the `prudentdata-db` PostgreSQL database.

After applying the Blueprint, open the **prudentdata** service and set these secret values under **Environment**:

| Key | Value |
|---|---|
| `PAYSTACK_SECRET` | Paystack test secret key initially (`sk_test_...`) |
| `QWIKTOP_API_KEY` | Your private Qwiktop API key |
| `QWIKTOP_WEBHOOK_SECRET` | Optional signing secret configured for your Qwiktop webhook |
| `ADMIN_USER` | A new admin username |
| `ADMIN_PASSWORD` | A strong, unique admin password |

The Blueprint provides `DATABASE_URL`, `QWIKTOP_BASE_URL`, `SECRET_KEY`, `SITE_URL`, `ALLOWED_ORIGIN`, and `DELIVERY_LIVE=false`. Add `QWIKTOP_API_KEY` as a secret in Render. Keep `DELIVERY_LIVE=false` during catalogue and sandbox checks.

Save the environment variables and deploy. Do not set `DELIVERY_LIVE=true` until the Qwiktop plan IDs and prices have been verified, webhook delivery has been tested, and you have explicitly decided to enable real fulfilment.

## Paystack configuration

Configure the Paystack webhook URL as:

`https://prudentdata.onrender.com/api/paystack/webhook`

The customer callback returns to `https://prudentdata.onrender.com/track.html`. When Paystack redirects the customer back with a `reference`, the tracking page calls `GET /api/paystack/confirm`; the backend independently verifies the transaction with Paystack before advancing the matching pending order and starting delivery. The signed `POST /api/paystack/webhook` remains the server-to-server confirmation path. Both paths use the same idempotent reconciliation function, so a duplicate confirmation does not intentionally submit a second supplier order. Frontend API requests use the same website origin.

## Qwiktop configuration

Use the Qwiktop reseller API base URL:

`https://qwiktop.com/api/v1`

Configure its webhook URL as:

`https://prudentdata.onrender.com/api/qwiktop/webhook`

Set the webhook signing secret in `QWIKTOP_WEBHOOK_SECRET`. Configure the same secret and webhook URL in your Qwiktop Developer settings. The webhook signature is HMAC-SHA256 in `X-Qwiktop-Signature`.

The admin dashboard (`/admin.html`) can fetch Qwiktop data plans and wallet balance. The returned Qwiktop catalogue is shown as JSON for inspection. Add each plan with its verified network, size, Qwiktop plan ID, wholesale cost, and retail price. The plan ID is the `id` returned by `GET /data-plans`; it is not the bundle size. Set wholesale cost from your account response and choose the retail price separately.

## Database migration note

On startup, the API creates missing tables and adds the columns required by this version to an existing PostgreSQL database. Back up the database before deploying schema changes. This migration is intentionally PostgreSQL-specific.

## Before accepting real orders

- Rotate any credentials that were present in the previously shared ZIP archive.
- Confirm the Qwiktop API key and account wallet.
- Confirm every Qwiktop plan ID and wholesale price from your API response.
- Test Paystack using test credentials.
- Test the Qwiktop data plans and balance endpoints without placing a paid order.
- Test webhook signatures and order status reconciliation.
- Verify Paystack refund handling and the provider's final refund status.
- Only then consider enabling live delivery and live Paystack credentials.

## Known operational limitation

This package provides safe status handling and `refund_pending` / `refund_review` states, but it does not yet poll Paystack for final refund settlement. An administrator must confirm final refund status with Paystack before telling a customer that funds have returned. If the refund request times out, the order is sent to manual review rather than automatically submitting a second refund. Also, the supplier product catalogue is displayed for inspection but is not auto-imported because its account-specific JSON structure has not yet been captured and verified.
