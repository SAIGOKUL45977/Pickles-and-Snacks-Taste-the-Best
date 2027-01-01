# Jaadi & Crunch • Local 04

This is a complete local review build for a fictional portfolio store. It runs on the computer that starts it. Only use made-up details. There is no real payment or shipping. It does not connect to the live AWS store, Vercel or Supabase.

## Start on Windows 11

1. Keep the original ZIP. In File Explorer, right-click it and choose **Extract All**. Set the destination to `D:\Projects\Jaadi-Local-04`. Use a fresh, writable folder outside OneDrive and outside the other repositories.
2. Open `D:\Projects\Jaadi-Local-04\Jaadi-Crunch` and double-click **Start-Local.cmd**. Use your regular Windows account. The launcher expects 64-bit Python 3.12, the version already used for the reader test.
3. The first run downloads Python packages and PostgreSQL binaries into a separate .venv folder. Keep the window open. Choose **1** for Cash on Delivery and Razorpay Test Mode or **2** for Cash on Delivery only. Allow time for the first database initialization. No separate PostgreSQL setup, AWS key, database URL or .env file is needed.
4. Open [the store](http://localhost:5058/) if your default browser does not open it. Use localhost consistently. Browser cookies differ between localhost and 127.0.0.1.
5. Stop with **Ctrl+C** in the running window. Wait for it to return before restarting. On restart sign in again. Accounts, account carts, products, uploaded photos, orders and passkey registrations remain in this copy. Unsigned guest sessions may be lost on restart.

If Windows hides file extensions, Start-Local is the Windows Command Script. The following PowerShell 5.1 commands run the same launcher.

```powershell
Set-Location -LiteralPath 'D:\Projects\Jaadi-Local-04\Jaadi-Crunch'
.\Start-Local.cmd
```

## Review the new storefront first

Open **Explore Avakaya** from the home page. Switch the gallery image, try zoom and choose **500 g**. The pack costs ₹330, or ₹66 per 100 g. Add it, then choose and add one 250 g pack at ₹180. The badge should show 2. Select the cart icon. The two separate lines should total ₹510 before coupons. Increase the smaller pack once to get ₹690, then reduce it again. Remove both before trying the Mango example below.

The homepage, category shelves, shop, product view, cart page and shared navigation use the new design. Homepage bestsellers have no buying controls. Cart quantity edits save automatically with JavaScript enabled. If JavaScript is off, use Update cart. Once an order is delivered, choose Orders → Delivered → Write a review. Published ratings link from each shop card to the product’s customer reviews. The built-in food images are AI illustrations. All example names, prices and stock are for review only.

## Try one complete order

1. Choose **Shop now**, search for Mango Pickle and open the product. Add one 250 g and one 500 g pack separately. On a fresh copy the two lines total ₹340 with free delivery. One size never consumes the other size's stock.
2. Click **Sign in to checkout** and **Create account**. Use a made-up name and an address such as shopper@example.invalid. Choose a unique demo password of at least 15 characters. Do not reuse a real password.
3. Choose **Merge carts**, review quantities, then **Checkout**. Enter fictional contact details, a ten-digit mobile number starting with 6–9, and a six-digit PIN starting with 1–9. Apply **JAADI10** once. The example total becomes ₹306.
4. Select **Cash on delivery**. Place the demo order and inspect the receipt. A customer can cancel a confirmed order. Leave it active to try the owner actions below.
5. In **Account**, open **Set up password recovery** and generate a private offline code using the demo password. Keep it somewhere safe. A lost password can only be reset with a previously generated unused code. There is no email service.
6. For online checkout, choose **Razorpay · Test mode**. Use **My orders** to resolve older checkouts before paying again. Follow [the payment checks](PAYMENT-CHECK.md).

## One Windows launcher

Run **Start-Local.cmd**. The previous Start-Razorpay-Test.cmd shortcut also opens this menu.

- **1** enables COD and test checkout. It looks for this folder’s saved pair under your Windows account. If absent, enter the original Test Key ID and hidden Test Key Secret. Key format is validated locally. The provider checks the pair on the first API call.
- **2** enables COD only and skips credential access. Directly starting app_local.py without arguments also keeps Razorpay off.
- **3** uses a manually entered test pair. To resolve earlier payments and refunds, use the same key ID and secret that created them. Never switch to live keys.

At the save prompt, **Enter** keeps the new pair in memory for this run. **Y** saves or replaces the pair in Windows Credential Manager for this Windows login, computer and project path. Other software running under that Windows login could access it. Skip saving on a shared account. To remove the saved pair, stop the store and open Control Panel → Credential Manager → Windows Credentials → Generic Credentials. Find the JaadiCrunch/RazorpayTest entry printed by this launcher and remove it. This does not revoke the Razorpay key. If Windows storage is unavailable, the launcher uses session-only input. No plaintext file fallback is used.

For an isolated first-start check, run `.\.venv\Scripts\python.exe checks\clean_start.py`. It creates a temporary database. See [EC2 readiness](EC2-READINESS.md) before planning a separate deployment.

## Owner and recruiter views

- Open [Owner login](http://localhost:5058/admin/login) in a separate browser profile to keep your customer session active. During first setup, paste the private, single-use setup code printed in the terminal and create a localhost test passkey in a recent Chrome or Edge version. Use a test profile and the browser's device verification prompt. No shared admin password exists.
- Save the displayed recovery code offline and choose **I saved the code**. Sign in with the passkey. Keep both kinds of codes private. If the device is lost, use **Lost your passkey?** and the recovery code. The replacement invalidates prior owner sessions. If both are lost, use a fresh extraction for a new demo.
- On **Orders**, select Processing, Shipped and Delivered in sequence, saving each change, then use Collect COD. Check the customer's order history and points. Publish a delivered buyer's review in **Reviews**. Cancel a separate paid demo order before shipping and record its refund separately.
- On **Products**, use **Add product** to add details, weights, prices, stock and a cover in one form. Use your own still JPEG, PNG or WebP photo up to 2 MiB and 12 megapixels. Save, then edit to associate other photos with individual weights. Archive products to preserve history. Existing plan items are protected.
- **View Store** is read-only. An owner sign-in in the same browser replaces the shopper session. The shopper's saved account cart persists for their next sign-in. Sign out of the owner profile before shopping.
- The footer opens a separate static recruiter demo with fictional records. It has no write access.

## Test, storage and limits

Double-click **Run-Tests.cmd** to run the server checks using disposable PostgreSQL data. This takes several minutes and leaves the store data alone. Optional browser tests use the separate Playwright package and Chromium. Stop the app first, then run the following from the extracted folder after initial setup.

```powershell
.\.venv\Scripts\python.exe -m pip install playwright
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe browser_checks.py
```

The automated browser run uses disposable data, a virtual authenticator and port 5058. It creates no real payments or external accounts.

- Keep .local and .venv private. The first contains local database credentials, account records and uploads. Never share a used folder. To start clean, extract the original ZIP to a new folder. Leave the existing copy intact. Run only one copy at a time.
- If the launcher reports an error, read the first error above the pause prompt. Check that port 5058 is free, Python 3.12 is on PATH and the first install can reach PyPI. For a failed first initialization, use a fresh extraction in a short writable path. Share only redacted error text.
- The database starts on a free loopback port. The subscription worker checks once a minute while the app is open. Boxes, coupons, shipping and payments are simulations. Points have no cash value. Membership tiers and redemption remain deferred.
- The starter data uses 15 local recipes, 33 independently stocked packs and 12 fictional units per pack. Mango is ₹120, ₹220 and ₹400. The preview's Ginger Pickle and Kara Boondi remain separate from older Spicy Garlic and Jantikalu examples. No hosted product IDs were changed. Test illustrations must be replaced with actual product photos before commercial use.
- This archive is for local testing only. The local writer spans multiple customer records. Flask checks account ownership. Deployment requires narrower database roles, trusted HTTPS hosts, production passkey settings, a single scheduler, shared media and tested backups. Do not deploy the local launcher or run the local SQL files in Supabase.

## Source map

Start with app_local.py and shop.py. The current storefront uses templates/shop.html, its partials and static/theme.css. The new layout and interactions live in static/pantry.css and static/pantry.js. Owner pages use templates/owner.html and static/owner.css. Cart quantity changes use static/basket.js. The checks/fixtures directory keeps earlier HTML samples only for the catalogue regression tests. To change starter pack data for a new test, work on a separate extraction before its first launch. Once initialized, use the owner editor for updates.
