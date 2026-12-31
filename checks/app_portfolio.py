"""Read-only Phase 3D storefront for the Pickles & Snacks PostgreSQL catalog.

Reuses the existing, UNCHANGED templates/index.html, templates/products.html,
and templates/product_detail.html. No user auth, orders, payments or database
writes are enabled. This is not ready for public deployment.

Run locally: python app_portfolio.py  -> http://127.0.0.1:5001/
"""
from __future__ import annotations

import os
import secrets

from flask import Flask, Response, abort, jsonify, render_template, request

from db_portfolio import PortfolioCatalog


def create_app(catalog: PortfolioCatalog | None = None) -> Flask:
    app = Flask(__name__, template_folder='fixtures')
    # Temporary per-process secret for read-only preview sessions only.
    # Before implementing accounts, configure a stable, private FLASK_SECRET_KEY.
    app.secret_key = os.getenv("FLASK_SECRET_KEY") or secrets.token_hex(32)
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )
    catalog = catalog if catalog is not None else PortfolioCatalog()

    @app.context_processor
    def inject_globals():
        # Auth and cart aren't implemented in this phase.
        return {"cart_count": 0}

    @app.get("/")
    def index():
        items = catalog.list_products(limit=6)
        featured = [p for p in items if "bestseller" in p.get("Tags", [])]
        return render_template("index.html", products=items, featured=featured)

    @app.get("/products")
    def products():
        category = request.args.get("category") or None
        food_type = request.args.get("food_type") or None
        search = request.args.get("search", "")
        items = catalog.list_products(
            category=category, food_type=food_type, search=search, limit=100
        )
        return render_template(
            "products.html",
            products=items,
            categories=catalog.list_categories(),
            selected_category=category or "",
            search=search,
        )

    @app.get("/product/<product_id>")
    def product_detail(product_id: str):
        product = catalog.get_product(product_id)
        if product is None:
            abort(404)
        candidates = catalog.list_products(category=product["Category"], limit=30)
        recommendations = [
            p for p in candidates if p["ProductID"] != product_id
        ][:3]
        return render_template(
            "product_detail.html",
            product=product,
            stock=product["Stock"],  # default weight only; not checkout stock
            recommendations=recommendations,
            image_exists=product["image_exists"],
            image_path=product["image_path"],
        )

    @app.get("/api/inventory/<product_id>")
    def get_inventory(product_id: str):
        variant_id = request.args.get("variant_id") or None
        inventory = catalog.get_inventory(product_id, variant_id=variant_id)
        if inventory is None:
            abort(404)
        response = jsonify(inventory)
        response.headers["Cache-Control"] = "no-store"
        return response

    def unavailable():
        return Response(
            "Portfolio catalog preview only. Account registration, login, "
            "cart, orders, subscriptions and payments are not enabled yet. "
            "No real orders or payments are accepted.\n",
            status=501,
            mimetype="text/plain",
        )

    # Existing templates link to these routes. Respond explicitly rather than
    # silently emulating authentication or allowing state-changing actions.
    for path, endpoint in (
        ("/login", "login"),
        ("/register", "register"),
        ("/subscriptions", "subscriptions"),
        ("/cart", "cart"),
        ("/my-orders", "my_orders"),
        ("/dashboard", "dashboard"),
        ("/logout", "logout"),
    ):
        app.add_url_rule(path, endpoint=endpoint, view_func=unavailable, methods=["GET"])

    return app


app = create_app()

if __name__ == "__main__":
    # Local catalog preview only. Never enable Flask debugger on public hosts.
    app.run(host="127.0.0.1", port=5001, debug=False)
