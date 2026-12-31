"""Read-only seven-table PostgreSQL *catalog slice* for Pickles & Snacks.

This module covers products + product_variants + inventory, not checkout/auth.
It is not wired into the existing Flask apps. It requires the draft
pickles_demo seven-table schema (NOT the previous six-table schema).

- Legacy Jinja-friendly fields: ProductID, Name, Category, Price, Stock, etc.
- New fields: FoodType, Variants, DefaultVariantID, StartingPrice,
  TotalStock, HasVariants. Price/Stock describe ONLY the default variant.
- Every user-provided filter is parameterized; no writes or AWS calls.
- A database role with explicit read privileges and compatible RLS policies
  is required before any real connection will work.
"""
from __future__ import annotations

import os
import re
from decimal import Decimal
from typing import Any, Callable
from uuid import UUID

PRODUCT_ID_RE = re.compile(r"^P[0-9]{3,8}$")
SAFE_IMAGE_RE = re.compile(
    r"^images/products/[A-Za-z0-9][A-Za-z0-9_.-]*\.(?:jpg|jpeg|png|webp)$",
    re.IGNORECASE,
)
ALLOWED_CATEGORIES = {"Pickles", "Snacks"}
ALLOWED_FOOD_TYPES = {"Veg", "Non-Veg"}


def connect_postgres():
    """Create server-side psycopg connection; never use client-side secrets.

    For a serverless deployment, configure a suitable transaction-pooler URL
    privately in PORTFOLIO_DATABASE_URL. No Supabase connection is created
    while importing this module or running mocked unit tests.
    """
    url = os.environ.get("PORTFOLIO_DATABASE_URL")
    if not url:
        raise RuntimeError("PORTFOLIO_DATABASE_URL is not configured")
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as exc:
        raise RuntimeError("Install psycopg[binary] before connecting to PostgreSQL") from exc
    return psycopg.connect(url, row_factory=dict_row, connect_timeout=5)


def _money(value: Any) -> str:
    """Serialize PostgreSQL NUMERIC as an exact two-decimal INR amount."""
    return str(Decimal(str(value)).quantize(Decimal("0.01")))


def _variant_uuid(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        return None
    try:
        parsed = UUID(value)
    except (ValueError, AttributeError, TypeError):
        return None
    return str(parsed) if parsed.version is not None else None


class PortfolioCatalog:
    """Read-only catalog API for demo products with weight-specific options."""

    def __init__(self, connection_factory: Callable[[], Any] | None = None):
        self._connect = connection_factory or connect_postgres

    def _read(self, statement: str, parameters: tuple = ()) -> list[dict]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(statement, parameters)
                return list(cur.fetchall())

    @staticmethod
    def _variant_from_row(row: dict) -> dict:
        """Keep IDs as strings for safe use in forms, cart, and JSON."""
        weight = int(row["weight_grams"])
        label = row.get("display_label") or (
            f"{weight // 1000} kg" if weight % 1000 == 0 else f"{weight} g"
        )
        stock = max(0, int(row.get("stock") or 0))
        return {
            "VariantID": str(row["variant_id"]),
            "ProductID": row["product_id"],
            "WeightGrams": weight,
            "WeightLabel": label,
            "Price": _money(row["price_inr"]),
            "Stock": stock,
            "InStock": stock > 0,
            "SKU": row.get("sku") or "",
        }

    @staticmethod
    def _to_template_product(row: dict, variants: list[dict]) -> dict:
        image = row.get("image_path") or ""
        if not SAFE_IMAGE_RE.fullmatch(image) or ".." in image:
            image = ""
        # Default is smallest weight. Checkout must select an explicit ID.
        variants = sorted(variants, key=lambda v: (v["WeightGrams"], v["VariantID"]))
        default = variants[0] if variants else None
        min_price = min((Decimal(v["Price"]) for v in variants), default=None)
        rating = row.get("rating")
        return {
            "ProductID": row["product_id"],
            "Name": row["name"],
            "Category": row["category"],
            "FoodType": row["food_type"],
            "Description": row.get("description") or "",
            "Tags": list(row.get("tags") or []),
            "Rating": str(rating) if rating is not None else "0.0",
            "image_exists": bool(image),  # path configured; doesn't check disk
            "image_path": image,
            "Variants": variants,
            "HasVariants": bool(variants),
            "DefaultVariantID": default["VariantID"] if default else None,
            "Price": default["Price"] if default else None,
            "StartingPrice": _money(min_price) if min_price is not None else None,
            "Stock": default["Stock"] if default else 0,
            "TotalStock": sum(v["Stock"] for v in variants),
        }

    def _read_variants(self, product_ids: list[str]) -> dict[str, list[dict]]:
        if not product_ids:
            return {}
        rows = self._read(
            """
            SELECT v.variant_id, v.product_id, v.weight_grams,
                   v.display_label, v.sku, v.price_inr,
                   COALESCE(i.stock, 0) AS stock
              FROM pickles_demo.product_variants AS v
              LEFT JOIN pickles_demo.inventory AS i
                ON i.variant_id = v.variant_id
             WHERE v.product_id = ANY(%s::text[]) AND v.is_active = TRUE
             ORDER BY v.product_id, v.weight_grams, v.variant_id
            """,
            (product_ids,),
        )
        result: dict[str, list[dict]] = {pid: [] for pid in product_ids}
        for row in rows:
            if row["product_id"] in result:
                result[row["product_id"]].append(self._variant_from_row(row))
        return result

    def list_products(
        self,
        *,
        category: str | None = None,
        food_type: str | None = None,
        search: str | None = None,
        limit: int = 50,
    ) -> list[dict]:
        """List active products and ALL active variants for those products.

        Limit applies to distinct products, not joined variant rows.
        This is a storefront read method, not inventory validation for orders.
        """
        if category is not None and category not in ALLOWED_CATEGORIES:
            return []
        if food_type is not None and food_type not in ALLOWED_FOOD_TYPES:
            return []
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("limit must be an integer between 1 and 100")
        if search is not None and not isinstance(search, str):
            raise ValueError("search must be text")
        search = (search or "").strip()[:120]
        escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        products = self._read(
            """
            SELECT p.product_id, p.name, p.category, p.food_type,
                   p.description, p.tags, p.rating, p.image_path
              FROM pickles_demo.products AS p
             WHERE p.is_active = TRUE
               AND (%s::text IS NULL OR p.category = %s)
               AND (%s::text IS NULL OR p.food_type = %s)
               AND (%s = '' OR p.name ILIKE %s ESCAPE '\\')
             ORDER BY p.product_id
             LIMIT %s
            """,
            (category, category, food_type, food_type, search, f"%{escaped}%", limit),
        )
        variants = self._read_variants([p["product_id"] for p in products])
        return [self._to_template_product(p, variants.get(p["product_id"], [])) for p in products]

    def get_product(self, product_id: str) -> dict | None:
        if not isinstance(product_id, str) or not PRODUCT_ID_RE.fullmatch(product_id):
            return None
        products = self._read(
            """
            SELECT p.product_id, p.name, p.category, p.food_type,
                   p.description, p.tags, p.rating, p.image_path
              FROM pickles_demo.products AS p
             WHERE p.product_id = %s AND p.is_active = TRUE
             LIMIT 1
            """,
            (product_id,),
        )
        if not products:
            return None
        variants = self._read_variants([product_id])
        return self._to_template_product(products[0], variants.get(product_id, []))

    def get_inventory(self, product_id: str, variant_id: str | None = None) -> dict | None:
        """Preview stock for a selected variant, defaulting to lowest weight.

        Never use the default or this unreserved value to authorize checkout.
        Cart and checkout must carry an explicit variant ID and recheck stock
        inside a server-side atomic transaction (not implemented here).
        """
        if variant_id is not None:
            variant_id = _variant_uuid(variant_id)
            if variant_id is None:
                return None
        product = self.get_product(product_id)
        if product is None:
            return None
        variants = product["Variants"]
        selected = next((v for v in variants if v["VariantID"] == variant_id), None) if variant_id else (
            variants[0] if variants else None
        )
        if variant_id and selected is None:
            return None
        stock = selected["Stock"] if selected else 0
        return {
            "product_id": product_id,
            "variant_id": selected["VariantID"] if selected else None,
            "weight_grams": selected["WeightGrams"] if selected else None,
            "stock": stock,
            "status": "In Stock" if stock > 0 else "Out of Stock",
        }

    def list_categories(self) -> list[str]:
        rows = self._read(
            """SELECT DISTINCT category FROM pickles_demo.products
               WHERE is_active = TRUE ORDER BY category"""
        )
        return [row["category"] for row in rows]
