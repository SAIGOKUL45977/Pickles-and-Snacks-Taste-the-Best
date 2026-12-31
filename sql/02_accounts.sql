-- Prerequisite: 01_catalogue.sql. One transaction, no public API grants.
BEGIN;
SET LOCAL search_path=pg_catalog,pickles_demo;
SET LOCAL lock_timeout='4s';
SET LOCAL statement_timeout='30s';
ALTER TABLE users
 ADD COLUMN account_role text NOT NULL DEFAULT 'customer'
 CHECK(account_role IN ('customer','owner','demo')),
 ALTER COLUMN password_hash DROP NOT NULL,
 ADD CONSTRAINT account_auth CHECK ((account_role='owner')=(password_hash IS NULL)),
 ADD UNIQUE(user_id,account_role);

CREATE TABLE pickles_demo.passkeys(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 user_id uuid NOT NULL,
 account_role text GENERATED ALWAYS AS ('owner'::text) STORED,
 FOREIGN KEY(user_id,account_role) REFERENCES users(user_id,account_role),
 credential_id bytea NOT NULL UNIQUE CHECK(length(credential_id)>0),
 public_key bytea NOT NULL CHECK(length(public_key)>0),
 rp_id text NOT NULL CHECK(length(rp_id)>0),
 label text NOT NULL,
 sign_count bigint NOT NULL DEFAULT 0 CHECK(sign_count>=0),
 created_at timestamptz NOT NULL DEFAULT now(),
 last_used_at timestamptz, revoked_at timestamptz,
 UNIQUE(id,user_id)
);
CREATE INDEX owner_keys ON passkeys(user_id,rp_id);
CREATE TABLE pickles_demo.challenges(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 user_id uuid NOT NULL REFERENCES users,
 challenge bytea NOT NULL UNIQUE CHECK(length(challenge)=32),
 host text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
 expires_at timestamptz NOT NULL DEFAULT now()+interval '3 minutes'
);
CREATE TABLE pickles_demo.sessions(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 token_digest bytea UNIQUE NOT NULL CHECK(length(token_digest)=32),
 user_id uuid NOT NULL, account_role text NOT NULL,
 FOREIGN KEY(user_id,account_role) REFERENCES users(user_id,account_role),
 passkey_id uuid, FOREIGN KEY(passkey_id,user_id) REFERENCES passkeys(id,user_id),
 CHECK((account_role='owner')=(passkey_id IS NOT NULL)),
 host text NOT NULL CHECK(length(host)>0),
 created_at timestamptz NOT NULL DEFAULT now(),
 last_seen timestamptz NOT NULL DEFAULT now(),
 expires_at timestamptz NOT NULL, revoked_at timestamptz,
 CHECK(expires_at>created_at)
);
CREATE INDEX user_sessions ON sessions(user_id) WHERE revoked_at IS NULL;
CREATE TABLE pickles_demo.addresses(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 user_id uuid NOT NULL REFERENCES users,
 recipient text NOT NULL CHECK(btrim(recipient)<>''),
 phone text NOT NULL CHECK(phone ~ '^[0-9]{10}$'),
 street text NOT NULL CHECK(btrim(street)<>''),
 city text NOT NULL CHECK(btrim(city)<>''),
 state text NOT NULL CHECK(btrim(state)<>''),
 pin text NOT NULL CHECK(pin ~ '^[1-9][0-9]{5}$'),
 is_default boolean NOT NULL DEFAULT false,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX user_addresses ON addresses(user_id);
CREATE UNIQUE INDEX one_default ON addresses(user_id) WHERE is_default;
CREATE TABLE pickles_demo.carts(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 user_id uuid REFERENCES users,
 guest_digest bytea CHECK(length(guest_digest)=32),
 CHECK(num_nonnulls(user_id,guest_digest)=1),
 state text NOT NULL DEFAULT 'open' CHECK(state IN ('open','merged','expired','ordered')),
 created_at timestamptz NOT NULL DEFAULT now(), expires_at timestamptz,
 CHECK(guest_digest IS NULL OR expires_at IS NOT NULL)
);
CREATE UNIQUE INDEX one_basket ON carts(user_id) WHERE state='open';
CREATE UNIQUE INDEX guest_basket ON carts(guest_digest);
CREATE TABLE pickles_demo.cart_items(
 cart_id uuid REFERENCES carts ON DELETE CASCADE,
 variant_id uuid REFERENCES product_variants,
 quantity integer NOT NULL CHECK(quantity>0),
 created_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(cart_id,variant_id)
);
CREATE TABLE pickles_demo.wishlist_items(
 user_id uuid REFERENCES users, product_id text REFERENCES products,
 created_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(user_id,product_id)
);
DO $$
DECLARE t text; r text;
BEGIN
 FOREACH t IN ARRAY ARRAY['users','passkeys','challenges','sessions','addresses','carts','cart_items','wishlist_items'] LOOP
  EXECUTE format('ALTER TABLE pickles_demo.%I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('REVOKE ALL ON pickles_demo.%I FROM PUBLIC',t);
  FOREACH r IN ARRAY ARRAY['pickles_catalog_reader','anon','authenticated','service_role'] LOOP
   IF EXISTS(SELECT FROM pg_roles WHERE rolname=r) THEN
    EXECUTE format('REVOKE ALL ON pickles_demo.%I FROM %I',t,r);
   END IF;
  END LOOP;
 END LOOP;
END $$;
COMMIT;
