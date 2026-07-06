"""
blueprints/admin.py — /admin-secret-2026 Control Tower.

The unusual route slug is a deliberate obscurity measure requested in the
brief ("Secure Control Tower"), but obscurity alone is not access control —
every route below is also gated by @admin_required, which checks the actual
authenticated user's role server-side.
"""
from functools import wraps
from datetime import datetime, timedelta

from flask import Blueprint, render_template, jsonify, abort, request
from flask_login import login_required, current_user

from models import (
    db, User, VendorProfile, MarketplaceItem, Order, OrderItem, OrderStatus,
    SOSAlert, UserRole, SubscriptionTier, SERVICE_CATEGORIES,
)

admin_bp = Blueprint("admin", __name__)


def admin_required(f):
    @wraps(f)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated or current_user.role != UserRole.ADMIN.value:
            abort(403)
        return f(*args, **kwargs)
    return wrapped


@admin_bp.route("/admin")
@login_required
@admin_required
def dashboard():
    total_users = User.query.count()
    total_vendors = VendorProfile.query.count()
    total_orders = Order.query.count()
    pending_verifications = VendorProfile.query.filter_by(is_verified=False).all()
    open_sos = SOSAlert.query.filter_by(status="OPEN").order_by(SOSAlert.created_at.desc()).all()

    return render_template(
        "admin_dashboard.html", total_users=total_users, total_vendors=total_vendors,
        total_orders=total_orders, pending_verifications=pending_verifications,
        open_sos=open_sos,
    )


@admin_bp.route("/admin/api/stats")
@login_required
@admin_required
def stats():
    orders = Order.query.all()
    revenue_paise = sum(o.platform_fee_paise for o in orders if o.status in (
        OrderStatus.COMPLETED.value, OrderStatus.PAID_OUT.value))

    by_category = {}
    for item in MarketplaceItem.query.all():
        by_category[item.category] = by_category.get(item.category, 0) + 1

    by_status = {}
    for o in orders:
        by_status[o.status] = by_status.get(o.status, 0) + 1

    pro_count = VendorProfile.query.filter_by(subscription_tier=SubscriptionTier.PRO.value).count()
    free_count = VendorProfile.query.filter_by(subscription_tier=SubscriptionTier.FREE.value).count()

    boost_revenue_paise = sum(v.boost_spend_paise for v in VendorProfile.query.all())
    pro_revenue_paise = pro_count * 29900

    # last 14 days order volume
    since = datetime.utcnow() - timedelta(days=14)
    daily = {}
    for o in Order.query.filter(Order.created_at >= since).all():
        d = o.created_at.strftime("%Y-%m-%d")
        daily[d] = daily.get(d, 0) + 1
    days_sorted = sorted(daily.keys())

    return jsonify({
        "commission_revenue_rupees": round(revenue_paise / 100, 2),
        "boost_revenue_rupees": round(boost_revenue_paise / 100, 2),
        "subscription_revenue_rupees": round(pro_revenue_paise / 100, 2),
        "category_breakdown": by_category,
        "status_breakdown": by_status,
        "subscription_split": {"pro": pro_count, "free": free_count},
        "daily_labels": days_sorted,
        "daily_orders": [daily[d] for d in days_sorted],
    })


@admin_bp.route("/admin/verify/<int:vendor_id>", methods=["POST"])
@login_required
@admin_required
def verify_vendor(vendor_id):
    vendor = VendorProfile.query.get_or_404(vendor_id)
    vendor.is_verified = True
    db.session.commit()
    return jsonify({"ok": True})


@admin_bp.route("/admin/sos/<int:alert_id>/resolve", methods=["POST"])
@login_required
@admin_required
def resolve_sos(alert_id):
    alert = SOSAlert.query.get_or_404(alert_id)
    alert.status = "RESOLVED"
    db.session.commit()
    return jsonify({"ok": True})
