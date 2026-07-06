"""
blueprints/vendor.py — Shopify-style vendor panel: listings, earnings, tiering, boosts.
"""
from datetime import datetime, timedelta
from functools import wraps

from flask import Blueprint, render_template, request, jsonify, redirect, url_for, flash, abort
from flask_login import login_required, current_user

from models import (
    db, MarketplaceItem, VendorProfile, OrderItem, ItemType, UserRole,
    SubscriptionTier, SERVICE_CATEGORIES,
)
from payment_utils import create_order as create_razorpay_order, verify_payment_signature

vendor_bp = Blueprint("vendor", __name__)

BOOST_RATE_PAISE_PER_HOUR = 5000  # ₹50/hour featured-listing bid
PRO_TIER_MONTHLY_PAISE = 29900    # ₹299/month


def vendor_required(f):
    @wraps(f)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated or current_user.role not in (UserRole.WORKER.value, UserRole.BUSINESS.value):
            abort(403)
        if current_user.vendor_profile is None:
            abort(403)
        return f(*args, **kwargs)
    return wrapped


@vendor_bp.route("/vendor-dashboard")
@login_required
@vendor_required
def dashboard():
    vendor = current_user.vendor_profile
    items = vendor.items.order_by(MarketplaceItem.created_at.desc()).all()

    lines = OrderItem.query.filter_by(vendor_id=vendor.id).all()
    total_bookings = len(lines)
    gross_paise = sum(l.unit_price_paise * l.quantity for l in lines)

    return render_template(
        "vendor_dashboard.html", vendor=vendor, items=items, categories=SERVICE_CATEGORIES,
        total_bookings=total_bookings, gross_rupees=round(gross_paise / 100, 2),
        item_types=[t.value for t in ItemType],
        boost_rate_rupees=BOOST_RATE_PAISE_PER_HOUR / 100,
        pro_price_rupees=PRO_TIER_MONTHLY_PAISE / 100,
        free_cap=VendorProfile.FREE_TIER_MONTHLY_LEAD_CAP,
    )


@vendor_bp.route("/vendor/earnings-data")
@login_required
@vendor_required
def earnings_data():
    """JSON feed for the vendor's Chart.js earnings/bookings graph."""
    vendor = current_user.vendor_profile
    lines = OrderItem.query.filter_by(vendor_id=vendor.id).all()

    by_day = {}
    for l in lines:
        order = l.order
        day = order.created_at.strftime("%Y-%m-%d")
        by_day.setdefault(day, {"earnings": 0, "bookings": 0})
        by_day[day]["earnings"] += l.vendor_payout_paise / 100
        by_day[day]["bookings"] += 1

    days_sorted = sorted(by_day.keys())
    return jsonify({
        "labels": days_sorted,
        "earnings": [round(by_day[d]["earnings"], 2) for d in days_sorted],
        "bookings": [by_day[d]["bookings"] for d in days_sorted],
        "rating_avg": vendor.rating_avg,
        "rating_count": vendor.rating_count,
        "wallet_balance": vendor.wallet_balance_rupees,
    })


@vendor_bp.route("/vendor/item/create", methods=["POST"])
@login_required
@vendor_required
def create_item():
    vendor = current_user.vendor_profile
    form = request.form

    item_type = form.get("item_type", "")
    title = (form.get("title") or "").strip()
    description = (form.get("description") or "").strip()
    unit_label = (form.get("unit_label") or "").strip()

    errors = []
    if item_type not in [t.value for t in ItemType]:
        errors.append("Choose a valid listing type.")
    if not title or len(title) < 3:
        errors.append("Give the listing a title (3+ characters).")
    try:
        price_rupees = float(form.get("price_rupees", "0"))
        if price_rupees <= 0:
            raise ValueError
    except ValueError:
        errors.append("Enter a valid positive price.")
        price_rupees = 0

    if errors:
        for e in errors:
            flash(e, "error")
        return redirect(url_for("vendor.dashboard"))

    item = MarketplaceItem(
        vendor_id=vendor.id, item_type=item_type, title=title, description=description,
        category=vendor.category, price_paise=round(price_rupees * 100), unit_label=unit_label,
        image_url=(form.get("image_url") or "").strip(),
    )
    if item_type == ItemType.PRODUCT.value:
        item.stock_qty = max(0, int(form.get("stock_qty") or 0))
    if item_type == ItemType.HOTEL_ROOM.value:
        item.room_type = (form.get("room_type") or "").strip()
        item.max_guests = max(1, int(form.get("max_guests") or 1))

    db.session.add(item)
    db.session.commit()
    flash("Listing published.", "success")
    return redirect(url_for("vendor.dashboard"))


@vendor_bp.route("/vendor/item/<int:item_id>/toggle-active", methods=["POST"])
@login_required
@vendor_required
def toggle_item_active(item_id):
    item = MarketplaceItem.query.get_or_404(item_id)
    if item.vendor_id != current_user.vendor_profile.id:
        abort(403)
    item.is_active = not item.is_active
    db.session.commit()
    return jsonify({"ok": True, "is_active": item.is_active})


@vendor_bp.route("/vendor/item/<int:item_id>/delete", methods=["POST"])
@login_required
@vendor_required
def delete_item(item_id):
    item = MarketplaceItem.query.get_or_404(item_id)
    if item.vendor_id != current_user.vendor_profile.id:
        abort(403)
    db.session.delete(item)
    db.session.commit()
    flash("Listing removed.", "success")
    return redirect(url_for("vendor.dashboard"))


@vendor_bp.route("/vendor/subscription/downgrade", methods=["POST"])
@login_required
@vendor_required
def downgrade_subscription():
    vendor = current_user.vendor_profile
    vendor.subscription_tier = SubscriptionTier.FREE.value
    vendor.subscription_renews_at = None
    db.session.commit()
    flash("Reverted to the Free tier.", "success")
    return redirect(url_for("vendor.dashboard"))


@vendor_bp.route("/vendor/subscription/create-order", methods=["POST"])
@login_required
@vendor_required
def create_subscription_order():
    """Step 1 of a real Pro-tier upgrade: open a Razorpay order for one
    month of Pro. The tier only flips after /vendor/subscription/confirm
    verifies the resulting payment signature."""
    try:
        rp_order = create_razorpay_order(
            amount_paise=PRO_TIER_MONTHLY_PAISE,
            receipt=f"vendor{current_user.id}-pro-{datetime.utcnow().timestamp():.0f}",
            notes={"vendor_id": str(current_user.vendor_profile.id), "purpose": "pro_subscription"},
        )
    except RuntimeError as e:
        return jsonify({"ok": False, "error": str(e)}), 503
    return jsonify({"ok": True, **rp_order, "customer_name": current_user.name,
                     "customer_email": current_user.email or "", "customer_phone": current_user.phone or ""})


@vendor_bp.route("/vendor/subscription/confirm", methods=["POST"])
@login_required
@vendor_required
def confirm_subscription():
    body = request.get_json(silent=True) or {}
    if not verify_payment_signature(body.get("razorpay_order_id"), body.get("razorpay_payment_id"), body.get("razorpay_signature")):
        return jsonify({"ok": False, "error": "Payment could not be verified."}), 400

    vendor = current_user.vendor_profile
    vendor.subscription_tier = SubscriptionTier.PRO.value
    vendor.subscription_renews_at = datetime.utcnow() + timedelta(days=30)
    db.session.commit()
    return jsonify({"ok": True, "redirect": url_for("vendor.dashboard")})


@vendor_bp.route("/vendor/boost/create-order", methods=["POST"])
@login_required
@vendor_required
def create_boost_order():
    """Step 1 of a real featured-listing boost purchase."""
    try:
        hours = max(1, min(72, int(request.form.get("hours", 1))))
    except ValueError:
        hours = 1
    cost_paise = hours * BOOST_RATE_PAISE_PER_HOUR

    try:
        rp_order = create_razorpay_order(
            amount_paise=cost_paise,
            receipt=f"vendor{current_user.id}-boost-{datetime.utcnow().timestamp():.0f}",
            notes={"vendor_id": str(current_user.vendor_profile.id), "purpose": "boost", "hours": str(hours)},
        )
    except RuntimeError as e:
        return jsonify({"ok": False, "error": str(e)}), 503
    return jsonify({"ok": True, "hours": hours, **rp_order, "customer_name": current_user.name,
                     "customer_email": current_user.email or "", "customer_phone": current_user.phone or ""})


@vendor_bp.route("/vendor/boost/confirm", methods=["POST"])
@login_required
@vendor_required
def confirm_boost():
    body = request.get_json(silent=True) or {}
    if not verify_payment_signature(body.get("razorpay_order_id"), body.get("razorpay_payment_id"), body.get("razorpay_signature")):
        return jsonify({"ok": False, "error": "Payment could not be verified."}), 400

    try:
        hours = max(1, min(72, int(body.get("hours", 1))))
    except (TypeError, ValueError):
        hours = 1

    vendor = current_user.vendor_profile
    cost_paise = hours * BOOST_RATE_PAISE_PER_HOUR
    start = vendor.boosted_until if vendor.is_boosted else datetime.utcnow()
    vendor.boosted_until = start + timedelta(hours=hours)
    vendor.boost_spend_paise += cost_paise
    db.session.commit()
    return jsonify({"ok": True, "redirect": url_for("vendor.dashboard")})
