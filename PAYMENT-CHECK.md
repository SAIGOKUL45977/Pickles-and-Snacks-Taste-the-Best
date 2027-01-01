# Verify one Razorpay test purchase

Use a disposable local store and fictional details. Never enter a real UPI ID, bank PIN or card. Keep API keys out of Git, screenshots, issues and chat.

## Prepare

1. Run `Start-Local.cmd` and choose **1**. Use the same test key pair for the entire attempt. Choose **3** at startup if the saved keys belong to another test account. Leave the terminal open.
2. Sign in as a customer at [localhost](http://localhost:5058/). Use a separate browser profile for the [owner](http://localhost:5058/admin/login). Use localhost consistently. Opening View Store as the owner switches that profile to browse-only mode.
3. In [Stock](http://localhost:5058/admin/stock), search for `JC-AVK-250`. Record the **Available** count for Avakaya Pickle, 250 g. Leave the stock input alone. Record the **All orders** count on [Admin Orders](http://localhost:5058/admin/orders) with filters cleared. Avoid other orders or scheduled box runs during the test.
4. Check [My Orders](http://localhost:5058/my-orders) for any pending payment. If a previous checkout might have succeeded, use **Check payment status** before attempting another payment. Close a failed checkout and return to the cart if needed.

## Make the payment

1. Use a basket with just one Avakaya 250 g pack, quantity 1. At checkout use fictional delivery details, skip coupons and note the exact total including delivery.
2. Select **Razorpay · Test mode** → **Continue to Razorpay** → **Pay with Razorpay**.
3. If a UPI ID field is offered, use `success@razorpay`. Alternatively choose a test netbanking option and select **Success** on the simulated bank page. If the screen requests real banking credentials, stop.
4. Wait for the receipt. Note its full store order ID and time. If verification is delayed, return to **My Orders** and check the pending payment again. Do not pay twice.

## Compare the records

| Where | Expected result |
| --- | --- |
| My Orders | One new receipt marked **Confirmed** and **Razorpay test · Paid**. Reloading the receipt leaves the same order ID. |
| Admin Orders | Refresh and clear filters. The count increased by exactly one. Expand the order ID to match the full reference, pack, quantity and total. |
| Admin Stock | Refresh the same SKU. Available decreased by exactly one, for example 12 to 11. Other weights are unchanged. |
| [Razorpay Dashboard](https://dashboard.razorpay.com/) | Select Test Mode → Transactions → Payments. Find the test by time and amount and open its payment ID. Expect one **Captured** payment. Earlier failed attempts can appear separately. |

The store order ID, Razorpay order ID and Razorpay payment ID are different identifiers. An authorized payment still needs capture. If the dashboard shows Captured but the receipt is missing, keep the same test keys and use **Check payment status**. If the cart or price changed, look for a refund action. Do not create another payment or manually change stock to force a match.

The loopback launcher uses the signed checkout response and a server-side API check. It does not receive public webhooks. A fresh clone has its own database and will not show another copy's orders.

## Offline checks

From the project root after initial setup, run the following in PowerShell. The browser check requires the Playwright installation described in the README.

```powershell
.\.venv\Scripts\python.exe run_checks.py payments
.\.venv\Scripts\python.exe checks\payments_browser.py
```

These checks use temporary PostgreSQL databases and a simulated API. Only a separate sandbox purchase can verify a merchant account.

[Official checkout test instructions](https://razorpay.com/docs/payments/payment-gateway/web-integration/standard/integration-steps/)
