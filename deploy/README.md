# Jaadi & Crunch | EC2 preparation

**Private review only.** The local UI and customer payment/refund flow were accepted by the owner. This candidate has no authority to launch resources, change DNS or switch traffic. The staging hostname, available capacity and cost still need review. Do not deploy the Windows ZIP, overwrite the original EC2 site or copy its database.

## Target and boundaries

This is a single Linux host configuration for a fictional portfolio store. The reference environment uses Ubuntu 24.04, Python 3.12, PostgreSQL 16, nginx, systemd and Gunicorn. Use a **dedicated PostgreSQL cluster**. The named roles are cluster-wide. Keep the working AWS app and its DynamoDB tables separate. Select a final hostname under your control before enrolling a passkey. Do not enter real addresses or payment details.

* Only nginx should receive public web traffic. Gunicorn listens on loopback port 8058. PostgreSQL uses a local socket. Keep ports 8058 and 5432 closed externally. Limit administrative access to the operator. No cloud access keys are needed by this app.
* Use one unprivileged Linux account named `jaadi` for the services. Root owns code, configuration and the virtual environment. Store immutable releases under `/opt/jaadi/releases/<version>` and point `/opt/jaadi/current` at the selected release. Keep the cluster on persistent storage. Uploaded images are stored in PostgreSQL.
* Keep traffic private through all rehearsals. No public owner enrollment. Use a separate private review host or a disposable rehearsal cluster first. Confirm the cost and the rollback target before provisioning. If an existing instance is considered, first check available RAM, storage, current proxy routes and ports without altering the running site.
* The reader can access catalog data only. The writer is a trusted backend role with cross-customer permissions. Never expose it to browser clients. This demo is not a real merchant deployment.

## Prepare the private host after approval

1. Review the release archive. It excludes local data, credentials, the sample recruiter page, desktop launchers and tests. Extract as a new release, outside any document root. Review pinned dependencies in `deploy/requirements.txt` on the target platform. Build the environment inside the final versioned release directory, using a trusted builder. Do not install application code from an untrusted branch as root.

   ```sh
   python3.12 -m venv .venv
   .venv/bin/python -m pip install -r deploy/requirements.txt
   .venv/bin/python -m pip check
   .venv/bin/python -c "import ec2, gunicorn"
   ```

2. Use a dedicated cluster on the standard local socket path. Keep the administrator's existing local peer access. Add the following mappings to `pg_ident.conf` and place the corresponding local rules in `pg_hba.conf` before general rules. Do not replace unrelated rules. Reload and verify the rules with the database administrator.

   ```text
   # pg_ident.conf
   jaadi_map jaadi pickles_catalog_reader
   jaadi_map jaadi demo_writer
   # pg_hba.conf
   local jaadi_portfolio pickles_catalog_reader peer map=jaadi_map
   local jaadi_portfolio demo_writer            peer map=jaadi_map
   ```

3. On the **new empty cluster only**, create the database once. From the root-owned release directory, run these as the PostgreSQL administrator. The initializer checks its target, refuses existing roles and data, and performs one transaction. No service runs it on startup. A failed precondition means stop and inspect the target. Never drop existing objects to get past a check.

   ```sh
   sudo -u postgres createdb -h /var/run/postgresql -p 5432 jaadi_portfolio
   sudo -u postgres .venv/bin/python -B ec2_db.py init-empty-jaadi-portfolio
   sudo -u postgres .venv/bin/python -B ec2_db.py check-empty
   sudo -u jaadi .venv/bin/python -B -c 'from ec2_db import reader,writer; print(reader().execute("select count(*) as packs from product_variants").fetchone(), writer().execute("select count(*) from orders").fetchone())'
   ```

   Expect 15 products, 33 packs, 12 units per pack, one unclaimed owner and no customers, orders or financial history. The final command should show 33 and 0. The empty check is for the period **before enrollment**. After enrollment, stored passkeys are expected and the empty check will deliberately fail.

4. Use root-only environment files with permissions 0600 under `/etc/jaadi`. Put only `JAADI_HOST` in `host.env` using a lowercase hostname without scheme, path or port. Put the following in `web.env` as systemd environment assignments. Never paste values into chat, commit them, include them in an archive or expose them to client scripts.

   | Variable | Setting |
   | --- | --- |
   | JAADI_SESSION_KEY | Generate 32 random bytes encoded as 64 lowercase hexadecimal characters. Keep stable across restarts. |
   | JAADI_ENROLLMENT_CODE | Separate random URL-safe token from 32 random bytes, private enrollment only. Remove after registration. |
   | JAADI_PAYMENTS | Start with `cod` and omit all Razorpay variables. Switch to `test` only after the test webhook is ready. |
   | RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET, RAZORPAY_WEBHOOK_SECRET | Test mode only. Use the test prefix, original test pair and a distinct random webhook secret of at least 16 characters. Keep all values server-side except the checkout key ID. |

5. Review the systemd files and install them in `/etc/systemd/system`. Verify the actual executables with `systemd-analyze verify`, reload the daemon and start only `jaadi.service`. Check logs privately. Leave the timer off until enrollment and acceptance are complete. The service binds to loopback. The app rejects plain HTTP, including direct HTTP probes.

6. Install a valid certificate for the chosen hostname. Substitute the hostname in `jaadi.nginx.template` and set the correct certificate paths. Load this file from nginx's http context. Keep the deny rule and add only your operator address above it during review. Use a separate default server that rejects unknown hosts. Check `nginx -t` before a controlled reload. Verify the exact final HTTPS host, including a request from outside the allowed network. Configure certificate renewal. Do not expose the service port.

## Enroll, review, then decide

1. From the private, allowed browser visit `https://<host>/healthz` and confirm `enrolling`. Open `/admin/login`, enter the one-time code and save the offline recovery code privately. The storefront is blocked during setup. Once the passkey is created, remove the enrollment variable from the private environment file and restart the service before continuing to sign in. The same host must now return `ready`. A different domain or a leftover setup code intentionally stops startup.
2. Sign in on that host. Confirm 15 products, zero orders, zero customers and ₹0. Check no sample recruiter page or local launcher prompts are visible. Keep the owner profile separate from the customer profile. Confirm the owner preview cannot shop. Check the actual Linux database authentication, memory use, image upload and private backup restore on a separate rehearsal cluster.
3. For an approved, private integration rehearsal use only Razorpay Test Mode. The signed POST endpoint is `/payments/razorpay/webhook` for `payment.captured` and `order.paid`. The private nginx template blocks outside delivery by default. Allow only this exact POST route for the provider during the approved test, retaining TLS, signature verification and proxy headers. Confirm one payment creates one order, stock changes once, and retries or refunds cannot double-count. Record provider evidence separately. Do not test live money.
4. Use a separate final empty cluster for a clean launch if staging generated records. Re-enroll the owner on that final database and domain. Do not truncate the rehearsal database. Verify no customer or financial history transferred. Enable the single `jaadi-boxes.timer` only for the selected active database. Check its journal and next due time. Never start the Windows scheduler beside it.
5. Before traffic changes, save a private backup and verify recovery on a separate cluster, including roles, grants and stored images. Obtain explicit approval for cutover. Keep the previous deployment and routes available. If a check fails, isolate the candidate, stop its timer and return traffic to the known working site. Preserve candidate data and reconcile any intervening activity before retrying. Never restore over active writes.

## Verification status

The automated test in the Git branch is `checks/ec2_rehearsal.py`. It creates a temporary PostgreSQL cluster, uses a fictional hostname with a local test certificate and a virtual passkey, and never contacts AWS or Razorpay. On a Linux development machine use the full project test dependencies plus Playwright and Chromium. Run `python checks/ec2_rehearsal.py` as a non-root user for the socket test. The optional `--loopback` flag uses isolated TCP and disposable passwords when Unix sockets cannot be created. This alternate run does not verify the peer mapping. Never use the temporary certificate, browser test configuration or fixture credentials for hosting.

The isolated loopback run passed. The actual systemd executables, Gunicorn, nginx, Linux peer mapping, final domain, hosted webhook and cloud recovery are pending. No AWS resource has been created or modified.
