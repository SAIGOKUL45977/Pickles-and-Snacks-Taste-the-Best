"""The local catalogue has its own IDs. No production import or network access."""
import csv
from pathlib import Path
from uuid import UUID, uuid5

ROOT = Path(__file__).resolve().parent
NAMESPACE = UUID("61f80f51-643a-4c75-92be-a3bed0ca4f09")
CODES = dict(zip("MNG LEM GAR MUR MIX AVK GON CHA CHK PRW TOM GIN MUT CHE BOO".split(),
                 [f"P{n:03}" for n in range(1, 16)]))


def packs(filename=ROOT / "catalogue.csv"):
    products, skus, weights, ranks = {}, set(), set(), {}
    with open(filename, encoding="utf-8-sig", newline="") as source:
        for row in csv.DictReader(source):
            sku, code, pid = (row[k] for k in ("proposed_sku", "concept_code", "product_id"))
            grams, price, stock = (int(row[k]) for k in ("weight_grams", "demo_inr", "stock"))
            identity = tuple(row[k] for k in ("product", "category", "food_type", "proposed_description", "homepage_rank"))
            if (CODES.get(code) != pid or sku != f"JC-{code}-{grams}" or sku in skus or
                    (pid, grams) in weights or identity != products.setdefault(pid, identity) or
                    not (0 < grams <= 999999 and 0 < price < 10000000 and 0 <= stock < 10000000)
                    or not (ROOT / "static" / "art" / (pid + ".webp")).is_file()):
                raise ValueError(f"Invalid or conflicting pack {sku}")
            if row["homepage_rank"] and ranks.setdefault(row["homepage_rank"],pid) != pid:
                raise ValueError("Duplicate bestseller position")
            weights.add((pid, grams))
            skus.add(sku)
            yield pid, uuid5(NAMESPACE, sku), grams, price, stock, row
    if len(skus) != 33 or len(products) != 15 or set(ranks) != set("123456"):
        raise ValueError("Incomplete starter catalogue")


def initialize(conn, *, atomic=False):
    from seed_extra import extras
    rows = list(packs())
    q = conn.execute
    for name in ("00_base", "01_catalogue", "02_accounts", "03_checkout", "04_extensions"):
        ddl=(ROOT / "sql" / (name + ".sql")).read_text(encoding="utf-8")
        if atomic and name != "00_base":
            # Keep all schema changes inside the hosted bootstrap transaction.
            lines=ddl.splitlines()
            if lines.count("BEGIN;")!=1 or lines.count("COMMIT;")!=1:
                raise RuntimeError("Unexpected migration wrapper")
            ddl="\n".join(line for line in lines if line not in ("BEGIN;","COMMIT;"))
        q(ddl)
    if atomic:
        q("SET LOCAL search_path=pickles_demo,pg_catalog")
    with conn.transaction():
        seen = set()
        for pid, vid, grams, rupees, stock, row in rows:
            if pid not in seen:
                rank = row["homepage_rank"]
                q("""insert into products(product_id,name,category,food_type,description,tags,is_active,created_at)
                     values (%s,%s,%s,%s,%s,%s,true,now())""",
                  (pid,row["product"],row["category"],row["food_type"],row["proposed_description"],
                   ["bestseller",rank] if rank else []))
                seen.add(pid)
            q("""insert into product_variants(variant_id,product_id,weight_grams,sku,price_inr,is_active,created_at)
                 values(%s,%s,%s,%s,%s,true,now())""", (vid,pid,grams,row["proposed_sku"],rupees))
            q("insert into inventory(variant_id,stock,updated_at) values(%s,%s,now())",(vid,stock))
        q((ROOT / "sql/setup.sql").read_text(encoding="utf-8"))
        extras(q)
