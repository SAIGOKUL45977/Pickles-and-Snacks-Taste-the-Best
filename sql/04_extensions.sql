BEGIN;
SET LOCAL search_path=pg_catalog,pickles_demo;
SET LOCAL lock_timeout='4s';
SET LOCAL statement_timeout='30s';
LOCK TABLE subscriptions IN ACCESS EXCLUSIVE MODE;
DO $$ DECLARE k text;
BEGIN
 IF NOT EXISTS(SELECT FROM information_schema.columns WHERE table_schema='pickles_demo'
 AND table_name='subscriptions' AND column_name='subscription_id'
 AND (is_identity='YES' OR column_default IS NOT NULL))
 THEN RAISE EXCEPTION 'Verify subscription ID generator'; END IF;
 SELECT conname INTO STRICT k FROM pg_constraint WHERE conrelid='subscriptions'::regclass
 AND contype='u' AND pg_get_constraintdef(oid)='UNIQUE (user_id)';
 EXECUTE format('ALTER TABLE subscriptions DROP CONSTRAINT %I',k);
 SELECT conname INTO STRICT k FROM pg_constraint WHERE conrelid='subscriptions'::regclass
 AND contype='c' AND pg_get_constraintdef(oid) LIKE 'CHECK ((status = ANY%Active%Cancelled%';
 EXECUTE format('ALTER TABLE subscriptions DROP CONSTRAINT %I',k);
 SELECT conname INTO STRICT k FROM pg_constraint WHERE conrelid='subscriptions'::regclass
 AND contype='f' AND pg_get_constraintdef(oid) LIKE 'FOREIGN KEY (user_id) REFERENCES %users(user_id) ON DELETE CASCADE';
 EXECUTE format('ALTER TABLE subscriptions DROP CONSTRAINT %I',k);
END $$;
CREATE TABLE pickles_demo.plans(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), code text NOT NULL CHECK(code IN ('weekly','monthly','seasonal')),
 version integer NOT NULL CHECK(version>0), name text NOT NULL CHECK(btrim(name)<>''),
 diet text NOT NULL CHECK(diet IN ('Veg','Non-Veg')),price integer NOT NULL CHECK(price>0),
 created_at timestamptz DEFAULT now() NOT NULL, UNIQUE(code,diet,version), UNIQUE(id,code));
CREATE TABLE pickles_demo.plan_slots(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),plan uuid NOT NULL REFERENCES plans,
 variant uuid NOT NULL REFERENCES product_variants,qty integer NOT NULL CHECK(qty>0),
 price_group text NOT NULL CHECK(btrim(price_group)<>''), created_at timestamptz DEFAULT now() NOT NULL,
 UNIQUE(plan,variant),UNIQUE(id,plan));
CREATE TABLE pickles_demo.slot_options(
 slot uuid REFERENCES plan_slots,variant uuid REFERENCES product_variants,
 created_at timestamptz DEFAULT now() NOT NULL,PRIMARY KEY(slot,variant));
ALTER TABLE subscriptions ADD CHECK(status IN ('Active','Paused','Cancelled')),
 ADD FOREIGN KEY(user_id) REFERENCES users ON DELETE RESTRICT,
 ADD COLUMN plan_version uuid, ADD COLUMN next_date date, ADD COLUMN anchor_day int CHECK(anchor_day BETWEEN 1 AND 31),
 ADD COLUMN contact jsonb, ADD FOREIGN KEY(plan_version,plan_id) REFERENCES plans(id,code),
 ADD UNIQUE(subscription_id,plan_version),
 ADD CHECK(plan_version IS NULL OR num_nonnulls(next_date,anchor_day,contact)=3);
CREATE UNIQUE INDEX one_live ON subscriptions(user_id) WHERE status IN ('Active','Paused');
CREATE INDEX due ON subscriptions(next_date) WHERE status='Active';
CREATE TABLE pickles_demo.subscription_deliveries(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), subscription_id bigint NOT NULL, plan uuid NOT NULL,
 scheduled date NOT NULL, state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','shortage','ordered','skipped','cancelled')),
 order_id text UNIQUE REFERENCES orders,slot uuid,variant uuid,
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(subscription_id,scheduled),FOREIGN KEY(subscription_id,plan) REFERENCES subscriptions(subscription_id,plan_version),
 FOREIGN KEY(slot,plan) REFERENCES plan_slots(id,plan),FOREIGN KEY(slot,variant) REFERENCES slot_options MATCH FULL,
 CHECK((state='ordered')=(order_id IS NOT NULL)));
CREATE TABLE pickles_demo.delivery_rules(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), valid tstzrange NOT NULL CHECK(NOT isempty(valid)),
 fee integer NOT NULL CHECK(fee>=0), free_over integer CHECK(free_over>=0),
 created_at timestamptz NOT NULL DEFAULT now(),EXCLUDE USING gist(valid WITH &&));
INSERT INTO delivery_rules(valid,fee) VALUES(tstzrange(NULL,NULL),0);
CREATE TABLE pickles_demo.coupons(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),code text NOT NULL UNIQUE CHECK(code ~ '^[A-Z0-9_-]{1,32}$'),
 kind text NOT NULL CHECK(kind IN ('fixed','percent')), value integer NOT NULL CHECK(value>0 AND (kind='fixed' OR value<=100)),
 minimum integer NOT NULL DEFAULT 0 CHECK(minimum>=0),valid tstzrange NOT NULL CHECK(NOT isempty(valid)),
 total_limit int NOT NULL CHECK(total_limit>0),per_user int NOT NULL CHECK(per_user>0),
 enabled boolean NOT NULL DEFAULT false,created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE pickles_demo.coupon_redemptions(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),coupon uuid NOT NULL REFERENCES coupons,
 user_id uuid NOT NULL REFERENCES users,order_id text NOT NULL UNIQUE REFERENCES orders,
 amount integer NOT NULL CHECK(amount>0),reversed boolean NOT NULL DEFAULT false,created_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX uses_by_customer ON coupon_redemptions(coupon,user_id) WHERE NOT reversed;
CREATE TABLE pickles_demo.reviews(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id uuid NOT NULL REFERENCES users,
 product_id text NOT NULL REFERENCES products, line bigint NOT NULL UNIQUE REFERENCES order_items,
 rating integer NOT NULL CHECK(rating BETWEEN 1 AND 5),comment text NOT NULL,
 state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','published','hidden')),
 created_at timestamptz NOT NULL DEFAULT now(),UNIQUE(user_id,product_id));
CREATE TABLE pickles_demo.loyalty_entries(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id uuid NOT NULL REFERENCES users,
 order_id text NOT NULL REFERENCES orders, points integer NOT NULL CHECK(points<>0),
 reason text NOT NULL CHECK((reason='award' AND points>0) OR (reason='reversal' AND points<0)),
 created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(order_id,reason));
CREATE INDEX points_for_user ON loyalty_entries(user_id);
DO $$ DECLARE t text; r text;
BEGIN
 FOREACH t IN ARRAY ARRAY['plans','plan_slots','slot_options','subscription_deliveries','delivery_rules',
 'coupons','coupon_redemptions','reviews','loyalty_entries'] LOOP
 EXECUTE format('ALTER TABLE pickles_demo.%I ENABLE ROW LEVEL SECURITY',t);
 EXECUTE format('REVOKE ALL ON pickles_demo.%I FROM PUBLIC',t);
 FOREACH r IN ARRAY ARRAY['anon','authenticated','service_role','pickles_catalog_reader'] LOOP
 IF EXISTS(SELECT FROM pg_roles WHERE rolname=r) THEN
 EXECUTE format('REVOKE ALL ON pickles_demo.%I FROM %I',t,r);
 END IF;
 END LOOP;
 END LOOP;
 FOREACH t IN ARRAY ARRAY['plans','plan_slots','slot_options','loyalty_entries'] LOOP
 EXECUTE format('CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON pickles_demo.%I FOR EACH ROW EXECUTE FUNCTION keep_history()',t);
 END LOOP;
END $$;
-- A fully discounted demo order has zero cash to collect.
ALTER TABLE payments DROP CONSTRAINT payments_amount_check, ADD CHECK(amount>=0 AND amount<'Infinity'::numeric);
ALTER TABLE payment_events DROP CONSTRAINT payment_events_amount_check, ADD CHECK(amount>=0 AND amount<'Infinity'::numeric);
COMMIT;
