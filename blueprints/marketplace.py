"""
blueprints/marketplace.py — public catalog: home, directory, unified item detail.

Sorting rule (maximised monetization, point 2 of the brief):
    Boosted (featured) vendors' items sort first within their category, then by
    rating, then newest. This is computed in Python after a single indexed query
    rather than in SQL, keeping the query itself simple and cacheable.
"""
from datetime import datetime

from flask import Blueprint, render_template, request, jsonify, abort
from flask_login import current_user, login_required

from models import (
    db, MarketplaceItem, VendorProfile, User, Review, ItemType,
    LeadRequest, LeadMatch, SERVICE_CATEGORIES, UserRole,
)

marketplace_bp = Blueprint("marketplace", __name__)


@marketplace_bp.route("/")
def home():
    featured = (
        MarketplaceItem.query
        .join(VendorProfile)
        .filter(MarketplaceItem.is_active.is_(True))
        .filter(VendorProfile.boosted_until.isnot(None))
        .filter(VendorProfile.boosted_until > datetime.utcnow())
        .limit(8)
        .all()
    )
    if len(featured) < 8:
        extra = (
            MarketplaceItem.query
            .filter(MarketplaceItem.is_active.is_(True))
            .order_by(MarketplaceItem.created_at.desc())
            .limit(8 - len(featured))
            .all()
        )
        seen_ids = {i.id for i in featured}
        featured += [i for i in extra if i.id not in seen_ids]

    return render_template("home.html", featured=featured, categories=SERVICE_CATEGORIES)


def _sort_key(item):
    vendor = item.vendor
    boosted = 1 if vendor and vendor.is_boosted else 0
    rating = vendor.rating_avg if vendor and vendor.rating_avg else 0
    return (-boosted, -rating, -item.created_at.timestamp())


@marketplace_bp.route("/marketplace")
def directory():
    category = request.args.get("category", "").strip()
    query_text = request.args.get("q", "").strip().lower()
    item_type = request.args.get("type", "").strip()

    q = MarketplaceItem.query.join(VendorProfile).filter(MarketplaceItem.is_active.is_(True))
    if category:
        q = q.filter(MarketplaceItem.category == category)
    if item_type in [t.value for t in ItemType]:
        q = q.filter(MarketplaceItem.item_type == item_type)
    if query_text:
        like = f"%{query_text}%"
        q = q.filter(db.or_(MarketplaceItem.title.ilike(like), MarketplaceItem.description.ilike(like)))

    items = q.all()
    items.sort(key=_sort_key)

    return render_template(
        "marketplace.html", items=items, categories=SERVICE_CATEGORIES,
        active_category=category, active_type=item_type, query_text=query_text,
    )


@marketplace_bp.route("/item/<int:item_id>")
def item_detail(item_id):
    item = MarketplaceItem.query.get_or_404(item_id)
    vendor = item.vendor
    # Frictionless UX: show ALL of this vendor's active listings on one page —
    # services and products together — not a separate tab per type.
    sibling_items = (
        MarketplaceItem.query
        .filter_by(vendor_id=vendor.id, is_active=True)
        .filter(MarketplaceItem.id != item.id)
        .all()
    )
    reviews = item.reviews.order_by(Review.created_at.desc()).limit(20).all()
    return render_template("item_detail.html", item=item, vendor=vendor,
                            sibling_items=sibling_items, reviews=reviews)


@marketplace_bp.route("/item/<int:item_id>/review", methods=["POST"])
@login_required
def submit_review(item_id):
    item = MarketplaceItem.query.get_or_404(item_id)
    try:
        rating = int(request.form.get("rating", 0))
    except ValueError:
        rating = 0
    comment = (request.form.get("comment") or "").strip()[:1000]

    if rating < 1 or rating > 5:
        return jsonify({"ok": False, "error": "Rating must be between 1 and 5."}), 400

    review = Review(item_id=item.id, customer_id=current_user.id, rating=rating, comment=comment)
    db.session.add(review)

    vendor = item.vendor
    vendor.rating_sum += rating
    vendor.rating_count += 1

    db.session.commit()
    return jsonify({"ok": True, "new_average": item.rating_avg})


# ---------------------------------------------------------------------------
# Instant Quote Engine — broadcast one job to the top 3 matching vendors
# ---------------------------------------------------------------------------

@marketplace_bp.route("/request-quote", methods=["GET", "POST"])
@login_required
def request_quote():
    if request.method == "GET":
        return render_template("request_quote.html", categories=SERVICE_CATEGORIES)

    category = request.form.get("category", "").strip()
    description = (request.form.get("description") or "").strip()
    budget = request.form.get("budget_hint", "").strip()

    if category not in SERVICE_CATEGORIES or len(description) < 10:
        return render_template(
            "request_quote.html", categories=SERVICE_CATEGORIES,
            error="Pick a category and describe the job in at least 10 characters.",
        ), 400

    lead = LeadRequest(
        customer_id=current_user.id, category=category, description=description,
        budget_hint_paise=int(float(budget) * 100) if budget else None,
    )
    db.session.add(lead)
    db.session.flush()

    # Match the top 3 vendors in this category, ranked by boost then rating.
    candidates = VendorProfile.query.filter_by(category=category).all()
    candidates.sort(key=lambda v: (
        0 if v.is_boosted else 1,
        -(v.rating_avg or 0),
    ))
    for vendor in candidates[:3]:
        db.session.add(LeadMatch(lead_id=lead.id, vendor_id=vendor.id))

    db.session.commit()
    return render_template("request_quote_sent.html", matched_count=min(3, len(candidates)))
