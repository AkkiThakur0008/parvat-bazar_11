"""
models.py — Database schema for the Himachal Pradesh Local Marketplace.

Design note (unified catalog):
    Rather than separate tables for "services", "products", and "hotel rooms",
    everything a vendor sells lives in ONE table — MarketplaceItem — distinguished
    by an `item_type` flag. This is what lets a single vendor page show a
    plumber's hourly rate and the pipe fittings he sells side by side without a
    join, keeps list-scrolling queries to one indexed table scan, and lets the
    commission engine treat a taxi ride, a thangka painting, and a hotel night
    as the same kind of transaction.

All monetary values are stored as integers in paise (1/100 of a rupee) to avoid
floating point rounding bugs in the ledger. Helper properties expose rupee floats
for display.
"""
from datetime import datetime
from enum import Enum
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()

PLATFORM_COMMISSION_PERCENT = 12  # unified commission applied across ALL item types


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class UserRole(str, Enum):
    CUSTOMER = "CUSTOMER"
    WORKER = "WORKER"        # artisans, guides, plumbers, drivers, farmers
    BUSINESS = "BUSINESS"    # homestays / hotels / boutique shops
    ADMIN = "ADMIN"


class ItemType(str, Enum):
    PRODUCT = "PRODUCT"          # physical goods: honey, Chamba Rumal, apples
    SERVICE = "SERVICE"          # bookable time-based work: plumbing hour, trek day
    HOTEL_ROOM = "HOTEL_ROOM"    # bookable per-night inventory


class OrderStatus(str, Enum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    PAID_OUT = "PAID_OUT"
    CANCELLED = "CANCELLED"


class SubscriptionTier(str, Enum):
    FREE = "FREE"
    PRO = "PRO"


# 50+ categories spanning the required trades + Himachal-specific crafts.
SERVICE_CATEGORIES = [
    "Kullu & Kinnauri Weaver", "Thangka Painter", "Wood Carver", "Chamba Rumal Embroiderer",
    "Pashmina Spinner", "Metal Sculptor", "Pottery Artisan", "Organic Apple Farmer",
    "Organic Honey Producer", "Herb & Saffron Grower", "Local Homestay Host", "Boutique Hotel",
    "Certified Trekking Guide", "Mountaineering Instructor", "River Rafting Guide",
    "Local Taxi Driver", "Shared Cab / Route Driver", "Porter & Mule Service",
    "Plumber", "Electrician", "Mason", "Carpenter", "Painter (House)", "Welder",
    "AC & Refrigeration Technician", "Solar Panel Installer", "Roofing Specialist",
    "Makeup Artist", "Mehendi Artist", "Hair Stylist", "Tailor & Boutique Designer",
    "Photographer", "Videographer", "Event Decorator", "Caterer / Local Cook",
    "Priest / Pooja Services", "Yoga & Wellness Instructor", "Ayurvedic Practitioner",
    "Music & Dhol Performer", "Folk Dance Troupe", "Nursery & Landscaping",
    "Pest Control", "Appliance Repair", "Locksmith", "Moving & Packers",
    "Tour Operator", "Wildlife Safari Guide", "Fishing Guide", "Ski Instructor",
    "Home Tutor", "Computer & Mobile Repair", "Bakery & Local Confectioner",
    "Dairy & Cheese Producer", "Wool & Shawl Retailer",
]


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------

class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(180), unique=True, index=True, nullable=True)
    phone = db.Column(db.String(20), unique=True, index=True, nullable=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default=UserRole.CUSTOMER.value)
    language_pref = db.Column(db.String(5), default="en")
    oauth_provider = db.Column(db.String(20), nullable=True)  # 'google' | 'facebook' | 'phone' | None
    firebase_uid = db.Column(db.String(128), unique=True, index=True, nullable=True)
    phone_verified = db.Column(db.Boolean, default=False)
    email_verified = db.Column(db.Boolean, default=False)
    avatar_url = db.Column(db.String(400), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    vendor_profile = db.relationship("VendorProfile", backref="user", uselist=False,
                                      cascade="all, delete-orphan")
    orders = db.relationship("Order", backref="customer", lazy="dynamic",
                              foreign_keys="Order.customer_id")

    def set_password(self, raw_password):
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password):
        return check_password_hash(self.password_hash, raw_password)

    def to_dict(self):
        return {
            "id": self.id, "name": self.name, "email": self.email,
            "phone": self.phone, "role": self.role, "language_pref": self.language_pref,
        }


class VendorProfile(db.Model):
    """Extra structural data collected only from Workers/Businesses at onboarding."""
    __tablename__ = "vendor_profiles"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, unique=True)

    category = db.Column(db.String(80), nullable=False)
    bio = db.Column(db.Text, default="")
    operating_radius_km = db.Column(db.Integer, default=10)
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    live_available = db.Column(db.Boolean, default=True)  # live availability toggle

    # Driver-specific contextual fields
    route_start = db.Column(db.String(120), nullable=True)
    route_end = db.Column(db.String(120), nullable=True)
    coverage_area = db.Column(db.String(200), nullable=True)

    # Hotel/business-specific contextual fields
    gallery_json = db.Column(db.Text, default="[]")  # JSON list of image URLs

    # Verification & tiering
    is_verified = db.Column(db.Boolean, default=False)
    subscription_tier = db.Column(db.String(10), default=SubscriptionTier.FREE.value)
    subscription_renews_at = db.Column(db.DateTime, nullable=True)
    monthly_leads_used = db.Column(db.Integer, default=0)
    monthly_leads_reset_at = db.Column(db.DateTime, default=datetime.utcnow)

    # Featured-listing bidding system
    boosted_until = db.Column(db.DateTime, nullable=True)
    boost_spend_paise = db.Column(db.Integer, default=0)

    # Wallet / escrow ledger
    wallet_balance_paise = db.Column(db.Integer, default=0)
    rating_sum = db.Column(db.Integer, default=0)
    rating_count = db.Column(db.Integer, default=0)

    items = db.relationship("MarketplaceItem", backref="vendor", lazy="dynamic",
                             cascade="all, delete-orphan")

    @property
    def rating_avg(self):
        return round(self.rating_sum / self.rating_count, 1) if self.rating_count else None

    @property
    def is_boosted(self):
        return bool(self.boosted_until and self.boosted_until > datetime.utcnow())

    @property
    def wallet_balance_rupees(self):
        return round(self.wallet_balance_paise / 100, 2)

    FREE_TIER_MONTHLY_LEAD_CAP = 5


# ---------------------------------------------------------------------------
# Unified catalog
# ---------------------------------------------------------------------------

class MarketplaceItem(db.Model):
    __tablename__ = "marketplace_items"

    id = db.Column(db.Integer, primary_key=True)
    vendor_id = db.Column(db.Integer, db.ForeignKey("vendor_profiles.id"), nullable=False)

    item_type = db.Column(db.String(15), nullable=False)  # ItemType
    title = db.Column(db.String(160), nullable=False)
    description = db.Column(db.Text, default="")
    category = db.Column(db.String(80), nullable=False, index=True)

    price_paise = db.Column(db.Integer, nullable=False)
    unit_label = db.Column(db.String(40), default="")  # 'per hour', 'per 250g jar', 'per night'

    # PRODUCT-only
    stock_qty = db.Column(db.Integer, nullable=True)

    # HOTEL_ROOM-only
    room_type = db.Column(db.String(60), nullable=True)
    max_guests = db.Column(db.Integer, nullable=True)

    image_url = db.Column(db.String(300), default="")
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    order_items = db.relationship("OrderItem", backref="item", lazy="dynamic")
    reviews = db.relationship("Review", backref="item", lazy="dynamic",
                               cascade="all, delete-orphan")

    @property
    def price_rupees(self):
        return round(self.price_paise / 100, 2)

    @property
    def rating_avg(self):
        agg = [r.rating for r in self.reviews]
        return round(sum(agg) / len(agg), 1) if agg else None

    @property
    def in_stock(self):
        if self.item_type != ItemType.PRODUCT.value:
            return True
        return (self.stock_qty or 0) > 0


# ---------------------------------------------------------------------------
# Orders (covers bookings, product purchases, and hotel-room reservations)
# ---------------------------------------------------------------------------

class Order(db.Model):
    __tablename__ = "orders"

    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    status = db.Column(db.String(15), default=OrderStatus.PENDING.value)

    subtotal_paise = db.Column(db.Integer, default=0)
    platform_fee_paise = db.Column(db.Integer, default=0)
    total_paise = db.Column(db.Integer, default=0)

    razorpay_order_id = db.Column(db.String(64), nullable=True, index=True)
    razorpay_payment_id = db.Column(db.String(64), nullable=True)
    payment_status = db.Column(db.String(15), default="UNPAID")  # UNPAID | PAID

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    lines = db.relationship("OrderItem", backref="order", lazy="joined",
                             cascade="all, delete-orphan")

    @property
    def total_rupees(self):
        return round(self.total_paise / 100, 2)


class OrderItem(db.Model):
    __tablename__ = "order_items"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False)
    item_id = db.Column(db.Integer, db.ForeignKey("marketplace_items.id"), nullable=False)
    vendor_id = db.Column(db.Integer, db.ForeignKey("vendor_profiles.id"), nullable=False)

    quantity = db.Column(db.Integer, default=1)
    unit_price_paise = db.Column(db.Integer, nullable=False)
    scheduled_for = db.Column(db.DateTime, nullable=True)  # booking slot / check-in date

    vendor_payout_paise = db.Column(db.Integer, default=0)
    platform_fee_paise = db.Column(db.Integer, default=0)


class Review(db.Model):
    __tablename__ = "reviews"

    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(db.Integer, db.ForeignKey("marketplace_items.id"), nullable=False)
    customer_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    rating = db.Column(db.Integer, nullable=False)  # 1-5
    comment = db.Column(db.Text, default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class SOSAlert(db.Model):
    __tablename__ = "sos_alerts"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    latitude = db.Column(db.Float, nullable=False)
    longitude = db.Column(db.Float, nullable=False)
    message = db.Column(db.String(300), default="")
    status = db.Column(db.String(20), default="OPEN")  # OPEN | ACKNOWLEDGED | RESOLVED
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class LeadRequest(db.Model):
    """Instant Quote Engine — a customer broadcasts one job; top matches get it."""
    __tablename__ = "lead_requests"

    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    category = db.Column(db.String(80), nullable=False)
    description = db.Column(db.Text, nullable=False)
    budget_hint_paise = db.Column(db.Integer, nullable=True)
    status = db.Column(db.String(20), default="OPEN")  # OPEN | MATCHED | CLOSED
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    matches = db.relationship("LeadMatch", backref="lead", lazy="dynamic",
                               cascade="all, delete-orphan")


class LeadMatch(db.Model):
    __tablename__ = "lead_matches"

    id = db.Column(db.Integer, primary_key=True)
    lead_id = db.Column(db.Integer, db.ForeignKey("lead_requests.id"), nullable=False)
    vendor_id = db.Column(db.Integer, db.ForeignKey("vendor_profiles.id"), nullable=False)
    notified_at = db.Column(db.DateTime, default=datetime.utcnow)
