import os
import random
from datetime import datetime, timedelta, timezone  # Added timezone

from dotenv import load_dotenv
from flask import Flask, render_template
from flask_login import LoginManager, current_user

from models import (
    db, User, VendorProfile, MarketplaceItem, UserRole, ItemType,
    SERVICE_CATEGORIES,
)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))


def create_app():
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-key-change-in-production")
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + os.path.join(BASE_DIR, "instance", "marketplace.db")
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

    # --- Firebase (public/client-safe config only — never an admin/service key) ---
    app.config["FIREBASE_API_KEY"] = os.environ.get("FIREBASE_API_KEY", "")
    app.config["FIREBASE_AUTH_DOMAIN"] = os.environ.get("FIREBASE_AUTH_DOMAIN", "")
    app.config["FIREBASE_PROJECT_ID"] = os.environ.get("FIREBASE_PROJECT_ID", "")
    app.config["FIREBASE_APP_ID"] = os.environ.get("FIREBASE_APP_ID", "")

    # --- Razorpay ---
    app.config["RAZORPAY_KEY_ID"] = os.environ.get("RAZORPAY_KEY_ID", "")
    app.config["RAZORPAY_KEY_SECRET"] = os.environ.get("RAZORPAY_KEY_SECRET", "")

    db.init_app(app)

    login_manager = LoginManager()
    login_manager.login_view = "auth.login"
    login_manager.init_app(app)

    @login_manager.user_loader
    def load_user(user_id):
        return User.query.get(int(user_id))

    # --- Blueprints ---
    from blueprints.auth import auth_bp
    from blueprints.marketplace import marketplace_bp
    from blueprints.cart import cart_bp
    from blueprints.vendor import vendor_bp
    from blueprints.admin import admin_bp
    from blueprints.live import live_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(marketplace_bp)
    app.register_blueprint(cart_bp)
    app.register_blueprint(vendor_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(live_bp)

    @app.context_processor
    def inject_globals():
        cart_count = 0
        try:
            from flask import session
            cart_count = sum(l["quantity"] for l in session.get("cart", []))
        except Exception:
            pass
        return {
            "current_year": datetime.now(timezone.utc).year,  # FIX: Removed utcnow()
            "cart_count": cart_count,
            "firebase_config": {
                "apiKey": app.config["FIREBASE_API_KEY"],
                "authDomain": app.config["FIREBASE_AUTH_DOMAIN"],
                "projectId": app.config["FIREBASE_PROJECT_ID"],
                "appId": app.config["FIREBASE_APP_ID"],
            },
            "razorpay_key_id": app.config["RAZORPAY_KEY_ID"],
        }

    @app.errorhandler(403)
    def forbidden(e):
        return render_template("error.html", code=403,
                               message="You don't have permission to view this page."), 403

    @app.errorhandler(404)
    def not_found(e):
        return render_template("error.html", code=404, message="That page doesn't exist."), 404

    @app.errorhandler(500)
    def server_error(e):
        db.session.rollback()
        return render_template("error.html", code=500, message="Something went wrong on our end."), 500

    with app.app_context():
        db.create_all()
        _seed_initial_catalog()

    return app


def _seed_initial_catalog():
    """Populate an initial catalog on first run only (idempotent)."""
    if User.query.filter_by(role=UserRole.ADMIN.value).first():
        return  # already seeded

    admin = User(name="Platform Admin", email="akkithakurclasher@gmail.com", role=UserRole.ADMIN.value)
    admin.set_password("ikka12345")
    db.session.add(admin)

    initial_vendors = [
        dict(name="Deepa Thakur", category="Kullu & Kinnauri Weaver", email="deepa.weaves@example.com",
             bio="Third-generation Kinnauri shawl weaver from Sainj Valley.",
             items=[
                 ("PRODUCT", "Handwoven Kinnauri Shawl", "Pure wool, natural dyes, geometric border.", 3200, "per shawl", 12, None),
                 ("PRODUCT", "Kullu Cap (Traditional)", "Hand-embroidered wool cap.", 450, "per cap", 30, None),
                 ("SERVICE", "Custom Weaving Commission", "Design your own shawl pattern with the artisan.", 5500, "per piece", None, None),
             ]),
        dict(name="Tenzin Norbu", category="Thangka Painter", email="tenzin.thangka@example.com",
             bio="Trained in the Tibetan Buddhist monastery tradition of thangka painting in McLeod Ganj.",
             items=[
                 ("PRODUCT", "Medicine Buddha Thangka (Medium)", "Hand-painted, mineral pigments, 18x24 inch.", 18500, "per painting", 4, None),
                 ("SERVICE", "Thangka Painting Workshop", "Half-day introduction to thangka techniques.", 2200, "per person", None, None),
             ]),
        dict(name="Rakesh Sharma", category="Plumber", email="rakesh.plumbing@example.com",
             bio="15 years fixing pipes across Shimla and Kufri.",
             items=[
                 ("SERVICE", "Plumbing Callout (1 hour)", "Diagnosis + repair, parts billed separately.", 600, "per hour", None, None),
                 ("PRODUCT", "Brass Pipe Fitting Set", "Standard 1/2 inch fitting set, 6 pieces.", 850, "per set", 20, None),
             ]),
        dict(name="Himalayan Orchard Co.", category="Organic Apple Farmer", email="orchard@example.com",
             bio="High-altitude Royal Delicious apples from Kotgarh, organically grown.",
             items=[
                 ("PRODUCT", "Royal Delicious Apples (5kg box)", "Hand-picked, orchard-fresh.", 950, "per box", 60, None),
                 ("PRODUCT", "Raw Himalayan Honey (500g)", "Multi-floral honey from orchard hives.", 550, "per jar", 45, None),
             ]),
        dict(name="Snowline Treks", category="Certified Trekking Guide", email="snowline@example.com",
             bio="IMF-certified guides for Hampta Pass, Kheerganga, and Bhrigu Lake routes.",
             items=[
                 ("SERVICE", "Kheerganga Day Trek (Guided)", "Includes permits and safety gear briefing.", 1800, "per person", None, None),
                 ("SERVICE", "Hampta Pass 4-Day Trek", "Full-board guided crossing, camping included.", 9500, "per person", None, None),
             ]),
        dict(name="Manu Cabs", category="Local Taxi Driver", email="manucabs@example.com",
             bio="Airport transfers and hill-station routes, Kalka to Manali.",
             items=[
                 ("SERVICE", "Chandigarh Airport to Manali (Sedan)", "5-6 hour scenic drive, AC vehicle.", 4200, "per trip", None, None),
                 ("SERVICE", "Local Sightseeing (Full Day)", "8 hours / 80km within Manali.", 2500, "per day", None, None),
             ]),
        dict(name="The Ridge Homestay", category="Local Homestay Host", email="ridgehomestay@example.com",
             bio="Family-run homestay overlooking the Kullu valley, 4 rooms.", is_business=True,
             items=[
                 ("HOTEL_ROOM", "Valley View Double Room", "Queen bed, attached bath, mountain view balcony.", 2800, "per night", None, ("Deluxe Double", 2)),
                 ("HOTEL_ROOM", "Family Suite", "Two rooms, sitting area, sleeps 4.", 4200, "per night", None, ("Suite", 4)),
             ]),
    ]

    categories_used = set()
    for v in initial_vendors:
        user = User(name=v["name"], email=v["email"],
                    role=(UserRole.BUSINESS.value if v.get("is_business") else UserRole.WORKER.value))
        user.set_password("vendor12345")
        db.session.add(user)
        db.session.flush()

        vendor = VendorProfile(
            user_id=user.id, category=v["category"], bio=v["bio"],
            is_verified=random.choice([True, True, False]),
            rating_sum=random.randint(30, 48), rating_count=10,
        )
        if random.random() < 0.4:
            # FIX: Removed utcnow() and cast to a naive object if your DB expects naive dates
            now_utc_naive = datetime.now(timezone.utc).replace(tzinfo=None)
            vendor.boosted_until = now_utc_naive + timedelta(hours=random.randint(2, 48))
            vendor.subscription_tier = "PRO"
        db.session.add(vendor)
        db.session.flush()
        categories_used.add(v["category"])

        for entry in v["items"]:
            item_type, title, desc, price_rupees, unit, stock, hotel_meta = entry
            item = MarketplaceItem(
                vendor_id=vendor.id, item_type=item_type, title=title, description=desc,
                category=v["category"], price_paise=int(price_rupees * 100), unit_label=unit,
            )
            if item_type == "PRODUCT":
                item.stock_qty = stock
            if item_type == "HOTEL_ROOM" and hotel_meta:
                item.room_type, item.max_guests = hotel_meta
            db.session.add(item)

    db.session.commit()


# Expose the application instance globally for Gunicorn
app = create_app()

if __name__ == "__main__":
    app.run(debug=True, threaded=True)