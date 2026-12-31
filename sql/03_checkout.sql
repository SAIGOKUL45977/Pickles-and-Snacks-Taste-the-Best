BEGIN;
SET LOCAL search_path=pg_catalog,pickles_demo;
SET LOCAL lock_timeout='4s';
SET LOCAL statement_timeout='30s';
-- DDL is additive for historical records. Do not guess past payments.
DO $$ BEGIN
 IF NOT EXISTS(SELECT FROM information_schema.columns WHERE table_schema='pickles_demo'
 AND table_name='order_items' AND column_name='order_item_id'
 AND (is_identity='YES' OR column_default IS NOT NULL))
 THEN RAISE EXCEPTION 'Verify order line ID generation first'; END IF;
END $$;
ALTER TABLE inventory ADD COLUMN version bigint NOT NULL DEFAULT 0;
CREATE FUNCTION pickles_demo.bump_inventory() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog AS $$
BEGIN NEW.version:=OLD.version+1; NEW.updated_at:=clock_timestamp(); RETURN NEW; END $$;
CREATE TRIGGER bump_version BEFORE UPDATE ON inventory FOR EACH ROW EXECUTE FUNCTION bump_inventory();

ALTER TABLE orders ADD COLUMN checkout_ref uuid, ADD COLUMN cart_id uuid UNIQUE REFERENCES carts,
 ADD COLUMN subtotal_inr numeric(12,2), ADD COLUMN delivery_inr numeric(12,2),
 ADD COLUMN discount_inr numeric(12,2), ADD COLUMN delivery_contact jsonb,
 ADD COLUMN expected_by date, ADD UNIQUE(user_id,checkout_ref),
 ADD CONSTRAINT priced_snapshot CHECK (checkout_ref IS NULL OR (
 num_nonnulls(cart_id,subtotal_inr,delivery_inr,discount_inr,delivery_contact,expected_by)=6
 AND subtotal_inr>0 AND delivery_inr>=0 AND discount_inr BETWEEN 0 AND subtotal_inr
 AND total_inr=subtotal_inr+delivery_inr-discount_inr AND payment_is_demo));
CREATE TABLE pickles_demo.order_events(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),order_id text NOT NULL REFERENCES orders,
 prior text, status text NOT NULL,actor uuid NOT NULL REFERENCES users,
 reason text NOT NULL CHECK(btrim(reason)<>''),created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(order_id,status), CHECK(
 (prior IS NULL AND status='Confirmed') OR (prior IS NOT NULL AND
 (prior,status) IN (('Confirmed','Processing'),('Processing','Shipped'),('Shipped','Delivered'),
 ('Confirmed','Cancelled'),('Processing','Cancelled')))));
CREATE TABLE pickles_demo.stock_movements(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),variant_id uuid NOT NULL REFERENCES product_variants,
 delta integer NOT NULL CHECK(delta<>0),kind text NOT NULL, actor uuid NOT NULL REFERENCES users,
 reason text NOT NULL CHECK(btrim(reason)<>''),line_id bigint REFERENCES order_items,
 operation_id uuid NOT NULL UNIQUE, created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(line_id,kind), CHECK((line_id IS NULL AND kind='adjust') OR (line_id IS NOT NULL AND
 ((kind='sale' AND delta<0) OR (kind='restore' AND delta>0)))));
CREATE INDEX movement_pack ON stock_movements(variant_id,created_at);
CREATE TABLE pickles_demo.payments(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),user_id uuid NOT NULL REFERENCES users,
 attempt uuid NOT NULL, cart_id uuid NOT NULL REFERENCES carts,order_id text UNIQUE REFERENCES orders,
 method text NOT NULL CHECK(method IN ('COD','UPI','Card','NetBanking')),
 amount numeric(12,2) NOT NULL CHECK(amount>0 AND amount<'Infinity'::numeric),
 demo boolean NOT NULL DEFAULT true CHECK(demo),state text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(), UNIQUE(user_id,attempt),
 CHECK((order_id IS NULL AND state IN ('failed','cancelled')) OR
 (order_id IS NOT NULL AND state IN ('unpaid','paid','void','refund_due','refunded'))));
CREATE TABLE pickles_demo.payment_events(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),payment_id uuid NOT NULL REFERENCES payments,
 source text NOT NULL DEFAULT 'simulation' CHECK(source='simulation'), event_id uuid NOT NULL,
 kind text NOT NULL CHECK(kind IN ('failed','cancelled','capture','refund','void','refund_due','unpaid')),
 amount numeric(12,2) NOT NULL CHECK(amount>0 AND amount<'Infinity'::numeric),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),UNIQUE(source,event_id),UNIQUE(payment_id,kind));
CREATE FUNCTION pickles_demo.keep_history() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN RAISE EXCEPTION 'Immutable history' USING ERRCODE='23514'; END $$;
DO $$
DECLARE t text; r text;
BEGIN
 FOREACH t IN ARRAY ARRAY['order_events','stock_movements','payments','payment_events'] LOOP
  EXECUTE format('ALTER TABLE pickles_demo.%I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('REVOKE ALL ON pickles_demo.%I FROM PUBLIC',t);
  FOREACH r IN ARRAY ARRAY['anon','authenticated','service_role','pickles_catalog_reader'] LOOP
   IF EXISTS(SELECT FROM pg_roles WHERE rolname=r) THEN
    EXECUTE format('REVOKE ALL ON pickles_demo.%I FROM %I',t,r);
   END IF;
  END LOOP;
 END LOOP;
 FOREACH t IN ARRAY ARRAY['order_events','stock_movements','payment_events','order_items'] LOOP
 EXECUTE format('CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON pickles_demo.%I FOR EACH ROW EXECUTE FUNCTION pickles_demo.keep_history()',t);
 END LOOP;
END $$;
COMMIT;
