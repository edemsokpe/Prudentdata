# PrudentData

PrudentData is a Ghana data-bundle storefront built with a static HTML/CSS/JavaScript frontend, Python FastAPI backend, PostgreSQL, Paystack Hosted Checkout, and the Data Mines reseller API.

## Project layout

- `backend/` — FastAPI API, database models, Paystack and Data Mines integrations.
- `frontend/` — customer website, order tracking, and admin dashboard.
- `render.yaml` — Render Blueprint for one combined FastAPI web service and PostgreSQL database.

## Important safety defaults

- `DELIVERY_LIVE=false` is intentional. Orders are not sent to Data Mines while this is false.
- No sample or invented bundles are seeded. Add only products verified from your own Data Mines account.
- A supplier `pending` or `processing` reply is never shown as delivered.
- Uncertain supplier outcomes are checked by the same Data Mines `client_ref`; the app does not blindly create a second order.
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

The Blueprint creates:

- `prudentdata-api` — FastAPI backend.
- `prudentdata` — static frontend.
- `prudentdata-db` — PostgreSQL database.

After applying the Blueprint, open the **prudentdata** service and set these secret values under **Environment**:

| Key | Value |
|---|---|
| `PAYSTACK_SECRET` | Paystack test secret key initially (`sk_test_...`) |
| `RESELLER_KEY` | Your private Data Mines API key |
| `DATAMINES_WEBHOOK_SECRET` | Signing secret configured in the Data Mines dashboard |
| `ADMIN_USER` | A new admin username |
| `ADMIN_PASSWORD` | A strong, unique admin password |

The Blueprint provides `DATABASE_URL`, `RESELLER_URL`, `SECRET_KEY`, `SITE_URL`, `ALLOWED_ORIGIN`, and `DELIVERY_LIVE=false`.

Save the environment variables and deploy. Do not set `DELIVERY_LIVE=true` until the Data Mines product IDs and prices have been verified, webhook delivery has been tested, and you have explicitly decided to enable real fulfilment.

## Paystack configuration

Configure the Paystack webhook URL as:

`https://prudentdata.onrender.com/api/paystack/webhook`

The customer callback returns to the website tracking page. Frontend API requests use the same website origin. The backend verifies each successful payment directly with Paystack before sending a supplier order.

## Data Mines configuration

Use the Data Mines reseller API base URL:

`https://www.dataminesgh.com/api/reseller/v1`

Configure its webhook URL as:

`https://prudentdata.onrender.com/api/datamines/webhook`

Set the webhook signing secret in `DATAMINES_WEBHOOK_SECRET`. Confirm the exact signing secret and webhook setup in your Data Mines dashboard/documentation.

The admin dashboard (`/admin.html`) can fetch the supplier products and wallet balance. The returned product structure is shown as JSON because the supplier's exact account catalogue must be inspected before importing it. Add products with their verified network, size, product ID, wholesale cost, and retail price. Retail price should be calculated as wholesale price + GH₵0.70 only after confirming the account-specific wholesale cost.

## Database migration note

On startup, the API creates missing tables and adds the columns required by this version to an existing PostgreSQL database. Back up the database before deploying schema changes. This migration is intentionally PostgreSQL-specific.

## Before accepting real orders

- Rotate any credentials that were present in the previously shared ZIP archive.
- Confirm the Data Mines API key and account wallet.
- Confirm every product ID and wholesale price from your agent API response.
- Test Paystack using test credentials.
- Test the Data Mines products and balance endpoints without placing a paid order.
- Test webhook signatures and order status reconciliation.
- Verify Paystack refund handling and the provider's final refund status.
- Only then consider enabling live delivery and live Paystack credentials.

## Known operational limitation

This package provides safe status handling and `refund_pending` / `refund_review` states, but it does not yet poll Paystack for final refund settlement. An administrator must confirm final refund status with Paystack before telling a customer that funds have returned. If the refund request times out, the order is sent to manual review rather than automatically submitting a second refund. Also, the supplier product catalogue is displayed for inspection but is not auto-imported because its account-specific JSON structure has not yet been captured and verified.
