"""Offline catalog-adapter tests: fake DB; no Supabase, AWS, or credentials."""
import unittest
from decimal import Decimal
from uuid import UUID

from db_portfolio import PortfolioCatalog

V250 = "11111111-1111-4111-8111-111111111111"
V500 = "22222222-2222-4222-8222-222222222222"
V1000 = "33333333-3333-4333-8333-333333333333"

PRODUCT = {
    "product_id": "P001",
    "name": "Mango Pickle",
    "category": "Pickles",
    "food_type": "Veg",
    "description": "Demo product",
    "tags": ["spicy"],
    "rating": Decimal("4.8"),
    "image_path": "images/products/P001.jpg",
}


def variant(vid, product_id="P001", weight=250, price="120.00", stock=8, **overrides):
    return {
        "variant_id": UUID(vid),
        "product_id": product_id,
        "weight_grams": weight,
        "price_inr": Decimal(price),
        "stock": stock,
        "display_label": None,
        "sku": None,
        **overrides,
    }


class FakeCursor:
    def __init__(self, replies, calls):
        self.replies, self.calls = replies, calls

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, query, params):
        assert query.strip().upper().startswith("SELECT"), "Read-only SQL only"
        self.calls.append((query, params))

    def fetchall(self):
        return self.replies.pop(0)


class FakeConnection:
    def __init__(self, replies, calls):
        self.replies, self.calls = replies, calls

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def cursor(self):
        return FakeCursor(self.replies, self.calls)


class CatalogTests(unittest.TestCase):
    def make_catalog(self, *replies):
        calls = []
        responses = [list(x) for x in replies]
        return PortfolioCatalog(lambda: FakeConnection(responses, calls)), calls

    def test_product_fields_and_default_variant(self):
        cat, calls = self.make_catalog([PRODUCT], [
            variant(V500, weight=500, price="220.00", stock=3),
            variant(V250, weight=250, price="120.00", stock=9),
        ])
        p = cat.list_products()[0]
        self.assertEqual((p["ProductID"], p["Category"], p["FoodType"]), ("P001", "Pickles", "Veg"))
        self.assertEqual((p["Price"], p["StartingPrice"], p["Stock"]), ("120.00", "120.00", 9))
        self.assertEqual(p["TotalStock"], 12)
        self.assertEqual(p["DefaultVariantID"], V250)
        self.assertEqual([v["WeightGrams"] for v in p["Variants"]], [250, 500])
        self.assertTrue(p["image_exists"])
        self.assertIn("pickles_demo.product_variants", calls[1][0])
        self.assertIn("i.variant_id = v.variant_id", calls[1][0])

    def test_different_products_have_distinct_variants(self):
        other = {**PRODUCT, "product_id": "P002", "name": "Chicken Pickle", "food_type": "Non-Veg"}
        cat, calls = self.make_catalog([PRODUCT, other], [
            variant(V250, stock=4), variant(V1000, product_id="P002", weight=1000, price="650.00", stock=1),
        ])
        products = cat.list_products()
        self.assertEqual(len(products), 2)
        self.assertEqual([len(p["Variants"]) for p in products], [1, 1])
        self.assertEqual(products[1]["Variants"][0]["WeightLabel"], "1 kg")
        self.assertEqual(calls[1][1], (["P001", "P002"],))

    def test_default_weight_not_assumed_cheapest(self):
        cat, _ = self.make_catalog([PRODUCT], [
            variant(V250, weight=250, price="150.00"),
            variant(V500, weight=500, price="100.00"),
        ])
        p = cat.get_product("P001")
        self.assertEqual(p["Price"], "150.00")
        self.assertEqual(p["StartingPrice"], "100.00")

    def test_selected_inventory_tracks_specific_weight(self):
        cat, _ = self.make_catalog([PRODUCT], [
            variant(V250, stock=10), variant(V500, weight=500, price="220.00", stock=0),
        ])
        out = cat.get_inventory("P001", V500)
        self.assertEqual(out, {"product_id": "P001", "variant_id": V500, "weight_grams": 500,
                               "stock": 0, "status": "Out of Stock"})

    def test_default_inventory_is_explicit_variant_not_sum(self):
        cat, _ = self.make_catalog([PRODUCT], [
            variant(V250, stock=4), variant(V500, weight=500, price="220.00", stock=30),
        ])
        self.assertEqual(cat.get_inventory("P001")["stock"], 4)

    def test_foreign_product_variant_returns_none(self):
        cat, _ = self.make_catalog([PRODUCT], [variant(V250)])
        self.assertIsNone(cat.get_inventory("P001", V500))

    def test_malformed_variant_id_never_opens_connection(self):
        cat, calls = self.make_catalog([])
        self.assertIsNone(cat.get_inventory("P001", "not-a-uuid"))
        self.assertEqual(calls, [])

    def test_empty_variant_list_has_no_price_or_stock(self):
        cat, _ = self.make_catalog([PRODUCT], [])
        p = cat.get_product("P001")
        self.assertIsNone(p["Price"])
        self.assertFalse(p["HasVariants"])
        self.assertEqual(p["Stock"], 0)
        self.assertEqual(p["TotalStock"], 0)

    def test_missing_product(self):
        cat, calls = self.make_catalog([])
        self.assertIsNone(cat.get_product("P999"))
        self.assertIsNone(cat.get_product("../etc"))
        self.assertEqual(len(calls), 1)

    def test_search_parameterization_and_literal_wildcards(self):
        cat, calls = self.make_catalog([])
        self.assertEqual(cat.list_products(search="50%_", category="Pickles", food_type="Veg"), [])
        query, args = calls[0]
        self.assertNotIn("50%_", query)
        self.assertEqual(args, ("Pickles", "Pickles", "Veg", "Veg", "50%_", r"%50\%\_%", 50))
        self.assertEqual(len(calls), 1)  # avoids second query on no products

    def test_filtering_rejects_unknown_values_without_db(self):
        cat, calls = self.make_catalog([])
        self.assertEqual(cat.list_products(food_type="unknown"), [])
        self.assertEqual(cat.list_products(category="Other"), [])
        self.assertEqual(calls, [])

    def test_rejects_bad_limits_and_search_type(self):
        cat, _ = self.make_catalog()
        for invalid in (0, -2, 101, True, 1.5):
            with self.subTest(limit=invalid), self.assertRaises(ValueError):
                cat.list_products(limit=invalid)
        with self.assertRaises(ValueError):
            cat.list_products(search=123)

    def test_escapes_suspicious_image_path(self):
        cat, _ = self.make_catalog([{**PRODUCT, "image_path": "images/products/../../secret.jpg"}], [])
        p = cat.get_product("P001")
        self.assertEqual(p["image_path"], "")
        self.assertFalse(p["image_exists"])

    def test_stock_defaults_to_zero_if_row_missing(self):
        cat, _ = self.make_catalog([PRODUCT], [variant(V250, stock=None)])
        self.assertEqual(cat.get_product("P001")["Stock"], 0)

    def test_individual_category_listing(self):
        cat, calls = self.make_catalog([{"category": "Pickles"}, {"category": "Snacks"}])
        self.assertEqual(cat.list_categories(), ["Pickles", "Snacks"])
        self.assertEqual(len(calls), 1)

    def test_product_variant_label_override(self):
        cat, _ = self.make_catalog([PRODUCT], [variant(V250, display_label="Family Pack", sku="P001-250")])
        v = cat.get_product("P001")["Variants"][0]
        self.assertEqual(v["WeightLabel"], "Family Pack")
        self.assertEqual(v["SKU"], "P001-250")

    def test_no_sql_writes(self):
        cat, calls = self.make_catalog([PRODUCT], [variant(V250)])
        cat.list_products()
        self.assertEqual(len(calls), 2)
        self.assertTrue(all(q.strip().upper().startswith("SELECT") for q, _ in calls))


if __name__ == "__main__":
    unittest.main()
