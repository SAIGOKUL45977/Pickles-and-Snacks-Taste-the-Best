-- One-time migration. Run as schema owner with stop-on-error.
BEGIN;
SET LOCAL search_path = pg_catalog, pickles_demo;
SET LOCAL lock_timeout = '4s';
SET LOCAL statement_timeout = '30s';
LOCK TABLE pickles_demo.products, pickles_demo.product_variants, pickles_demo.inventory IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
 IF (SELECT count(*) FROM pg_class WHERE relnamespace='pickles_demo'::regnamespace
     AND relname IN ('products','product_variants','inventory') AND relrowsecurity) <> 3
 THEN RAISE EXCEPTION 'Expected three RLS-enabled catalogue tables'; END IF;
 IF EXISTS (SELECT FROM product_variants v LEFT JOIN inventory i USING(variant_id)
            WHERE v.is_active AND i.variant_id IS NULL)
 THEN RAISE EXCEPTION 'Resolve missing active stock before migrating'; END IF;
END $$;

ALTER TABLE products
 ADD COLUMN ingredients text,
 ADD COLUMN allergens text,
 ADD COLUMN storage_guidance text,
 ADD COLUMN shelf_life_days integer CHECK (shelf_life_days > 0),
 ADD COLUMN archived_at timestamptz,
 ADD CONSTRAINT archive_inactive CHECK (archived_at IS NULL OR NOT is_active);

-- The existing unique constraint aborts on any collision. Preserve existing codes.
UPDATE product_variants SET sku='PACK-'||variant_id WHERE sku IS NULL;
ALTER TABLE product_variants ALTER COLUMN sku SET NOT NULL;

-- Also require a stock row at commit for future active packs.
CREATE FUNCTION pickles_demo.require_pack_stock() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog,pickles_demo AS $$
DECLARE k uuid;
BEGIN
 IF TG_TABLE_NAME='inventory' THEN k:=OLD.variant_id; ELSE k:=NEW.variant_id; END IF;
 PERFORM 1 FROM product_variants WHERE variant_id=k FOR UPDATE;
 IF EXISTS (SELECT FROM product_variants v WHERE v.variant_id=k AND v.is_active
            AND NOT EXISTS (SELECT FROM inventory i WHERE i.variant_id=k))
 THEN RAISE EXCEPTION 'Active pack requires inventory' USING ERRCODE='23514'; END IF;
 RETURN NULL;
END $$;
REVOKE ALL ON FUNCTION pickles_demo.require_pack_stock() FROM PUBLIC;
CREATE CONSTRAINT TRIGGER pack_stock AFTER INSERT OR UPDATE OF is_active,variant_id ON product_variants
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION pickles_demo.require_pack_stock();
CREATE CONSTRAINT TRIGGER keep_stock AFTER DELETE OR UPDATE OF variant_id ON inventory
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION pickles_demo.require_pack_stock();

CREATE TABLE pickles_demo.product_images (
 image_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 product_id text NOT NULL REFERENCES products(product_id) ON DELETE RESTRICT,
 variant_id uuid,
 FOREIGN KEY (variant_id,product_id) REFERENCES product_variants(variant_id,product_id) ON DELETE RESTRICT,
 object_path text NOT NULL UNIQUE CHECK (object_path ~ '^[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*[.](jpg|jpeg|png|webp)$'),
 alt_text text NOT NULL CHECK (length(btrim(alt_text))>0),
 source text NOT NULL CHECK (length(btrim(source))>0),
 sort_order integer NOT NULL DEFAULT 0 CHECK (sort_order>=0),
 is_cover boolean NOT NULL DEFAULT false,
 created_at timestamptz NOT NULL DEFAULT now(),
 CHECK (NOT is_cover OR variant_id IS NULL)
);
CREATE UNIQUE INDEX one_product_cover ON product_images(product_id) WHERE is_cover;
CREATE INDEX gallery_sort ON product_images(product_id,sort_order,image_id);
CREATE INDEX pack_photos ON product_images(variant_id) WHERE variant_id IS NOT NULL;
ALTER TABLE product_images ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON product_images FROM PUBLIC, pickles_catalog_reader;
DO $$
DECLARE r text;
BEGIN
 FOREACH r IN ARRAY ARRAY['anon','authenticated','service_role'] LOOP
 IF EXISTS (SELECT FROM pg_roles WHERE rolname=r) THEN
 EXECUTE format('REVOKE ALL ON pickles_demo.product_images FROM %I',r);
 END IF;
 END LOOP;
END $$;
GRANT SELECT ON product_images TO pickles_catalog_reader;
-- Restrictive policies narrow existing permissive policies without relying on their names.
CREATE POLICY visible_packs ON product_variants AS RESTRICTIVE FOR SELECT TO pickles_catalog_reader
 USING (is_active AND EXISTS (SELECT FROM products p WHERE p.product_id=product_variants.product_id AND p.is_active));
CREATE POLICY visible_stock ON inventory AS RESTRICTIVE FOR SELECT TO pickles_catalog_reader
 USING (EXISTS (SELECT FROM product_variants v WHERE v.variant_id=inventory.variant_id AND v.is_active));
CREATE POLICY visible_gallery ON product_images FOR SELECT TO pickles_catalog_reader
 USING (EXISTS (SELECT FROM products p WHERE p.product_id=product_images.product_id AND p.is_active)
 AND (variant_id IS NULL OR EXISTS (SELECT FROM product_variants v WHERE v.variant_id=product_images.variant_id AND v.is_active)));
COMMIT;
