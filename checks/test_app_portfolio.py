"""Offline Flask integration tests; uses fake catalog (no PostgreSQL/AWS)."""
import unittest

from app_portfolio import create_app


PRODUCTS = [
    {
        "ProductID": "P001", "Name": "Mango Pickle", "Category": "Pickles",
        "FoodType": "Veg", "Description": "Traditional Andhra mango pickle",
        "Tags": ["bestseller"], "Rating": "4.5", "Price": "120.00",
        "Stock": 10, "image_exists": False, "image_path": "",
        "Variants": [{"VariantID": "11111111-1111-4111-8111-111111111111", "Stock": 10}],
    },
    {
        "ProductID": "P002", "Name": "Chicken Pickle", "Category": "Pickles",
        "FoodType": "Non-Veg", "Description": "Spicy chicken pickle",
        "Tags": [], "Rating": "4.0", "Price": "250.00",
        "Stock": 4, "image_exists": False, "image_path": "", "Variants": [],
    },
    {
        "ProductID": "P003", "Name": "Murukku", "Category": "Snacks",
        "FoodType": "Veg", "Description": "Crunchy snack",
        "Tags": [], "Rating": "4.6", "Price": "100.00",
        "Stock": 7, "image_exists": False, "image_path": "", "Variants": [],
    },
]


class FakeCatalog:
    def __init__(self):
        self.calls = []

    def list_products(self, *, category=None, food_type=None, search=None, limit=50):
        self.calls.append(("list_products", category, food_type, search, limit))
        items = [p for p in PRODUCTS
                 if (category is None or p["Category"] == category)
                 and (food_type is None or p["FoodType"] == food_type)
                 and (not search or search.casefold() in p["Name"].casefold())]
        return items[:limit]

    def list_categories(self):
        return ["Pickles", "Snacks"]

    def get_product(self, product_id):
        return next((p for p in PRODUCTS if p["ProductID"] == product_id), None)

    def get_inventory(self, product_id, variant_id=None):
        if product_id != "P001":
            return None
        expected = "11111111-1111-4111-8111-111111111111"
        if variant_id is not None and variant_id != expected:
            return None
        return {"product_id": product_id, "variant_id": expected,
                "weight_grams": 250, "stock": 10, "status": "In Stock"}


class PortfolioFlaskTests(unittest.TestCase):
    def setUp(self):
        self.catalog = FakeCatalog()
        self.app = create_app(self.catalog)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def test_home_renders_original_template(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"Mango Pickle", r.data)

    def test_shop_lists_products(self):
        r = self.client.get("/products")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"Chicken Pickle", r.data)

    def test_shop_category_filter(self):
        r = self.client.get("/products?category=Snacks")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"Murukku", r.data)
        self.assertNotIn(b"Mango Pickle", r.data)

    def test_shop_search_filter(self):
        r = self.client.get("/products?search=Mango")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"Mango Pickle", r.data)
        self.assertNotIn(b"Chicken Pickle", r.data)

    def test_food_type_passed_to_database_adapter(self):
        r = self.client.get("/products?food_type=Non-Veg")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"Chicken Pickle", r.data)
        self.assertNotIn(b"Mango Pickle", r.data)
        self.assertIn(("list_products", None, "Non-Veg", "", 100), self.catalog.calls)

    def test_detail_renders_and_recommends(self):
        r = self.client.get("/product/P001")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"Mango Pickle", r.data)
        self.assertIn(b"Chicken Pickle", r.data)

    def test_unknown_product_returns_404(self):
        self.assertEqual(self.client.get("/product/P999").status_code, 404)

    def test_default_variant_stock_api(self):
        r = self.client.get("/api/inventory/P001")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json["stock"], 10)
        self.assertEqual(r.headers["Cache-Control"], "no-store")

    def test_explicit_variant_stock_api(self):
        r = self.client.get(
            "/api/inventory/P001?variant_id=11111111-1111-4111-8111-111111111111"
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json["weight_grams"], 250)

    def test_unknown_variant_rejected(self):
        r = self.client.get(
            "/api/inventory/P001?variant_id=99999999-9999-4999-8999-999999999999"
        )
        self.assertEqual(r.status_code, 404)

    def test_disabled_login_and_subscriptions(self):
        self.assertEqual(self.client.get("/login").status_code, 501)
        self.assertEqual(self.client.get("/subscriptions").status_code, 501)

    def test_no_checkout_or_cart_mutations(self):
        self.assertEqual(self.client.post("/checkout").status_code, 404)
        self.assertIn(self.client.post("/cart/add/P001").status_code, (404, 405))


if __name__ == "__main__":
    unittest.main()
