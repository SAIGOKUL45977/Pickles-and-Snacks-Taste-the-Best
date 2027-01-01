# EC2 readiness for the portfolio store

**Decision on 1 January 2027 — hold deployment.** The approved Windows branch runs a local PostgreSQL development server. The preparation branch adds a separate hosted entry point. See [the private release guide](deploy/README.md). The earlier EC2 Flask app uses DynamoDB. Copying the local folder over that app would break the launch and login assumptions.

## Clean first release

Provision a separate, empty application database and media location. Keep the working deployment and the laptop copy intact for rollback. Run initialization exactly once before accepting visitors. Never run a reset on restart, upgrade or redeploy.

| Keep | Start empty |
| --- | --- |
| Approved catalog, pack weights, prices, photos, original stock and store settings | Customer accounts, addresses, carts, wishlists, reviews and points |
| Plan definitions, delivery rules and coupon definitions | Subscriptions, redemptions, orders, stock movements, payment attempts, refunds and revenue |
| Fresh owner enrollment on the final HTTPS domain | Local sessions, recovery codes, passkeys, test uploads and database backups |

Keep the customer and financial management pages. Derive counts and revenue from the fresh records. Never copy .local, .venv, credentials, test fixtures or local logs. Exclude the standalone static recruiter demo and its footer link from the public build if the launch must show no sample records. Razorpay Test Mode history belongs to the provider and is independent of the site's database. No provider history deletion is required.

## Before switching traffic

1. Prepare a server entry point with a production WSGI server behind HTTPS. Configure the real host, secure cookies, stable secrets, correct passkey origin and relying-party ID. Restrict owner enrollment and remove the local setup-code flow from public access.
2. Configure a persistent PostgreSQL store, application roles with limited privileges, migrations, durable image storage and a single scheduler. The bundled local role and cluster setup scripts are not a hosting configuration.
3. Keep COD simulated. Use only Razorpay test credentials held by the hosting environment. Configure the webhook secret separately, verify signatures over the raw request, and exercise retries, abandoned checkouts and test refunds. Never use live keys or real customer data.
4. Run acceptance tests in a disposable environment. Verify a single captured test creates one order and deducts stock once. A changed checkout must not create an order and the test refund must reach a final state. Confirm owner isolation, mobile checkout, restart persistence and backup restoration.
5. Check the untouched target database before the first release. Confirm all customer and transaction tables are empty, counts are zero, net collected is ₹0, and the catalog matches the approved starting inventory. Keep the release private until the owner has enrolled. Switch traffic only after approval and retain a tested rollback route.

The local `checks/clean_start.py` check validates the starter dataset only. It never connects to EC2 or resets an existing store.
