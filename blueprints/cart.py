"""
blueprints/cart.py — cart, checkout, and the order lifecycle / escrow state machine.

Unified commission engine (brief point: "Maximized Monetization"):
    Every OrderItem — whether it's a taxi ride, an hour of a plumber's time, a
    jar of honey, or a hotel room-night — runs through the exact same split:

        platform_fee   = round(line_total * PLATFORM_COMMISSION_PERCENT / 100)
        vendor_payout  = line_total - platform_fee

    Funds are modeled as an escrow ledger: money is *committed* at checkout
    (order -> CONFIRMED) but only *credited* to a vendor's wallet_balance_paise
    when the customer marks the order fulfilled (order -> COMPLETED/PAID_OUT).
    This mirrors how a real Stripe/Razorpay "Connect" style split-payment +
    escrow release would behave, without moving real money.
"""
from datetime import datetime

from flask import Blueprint, render_template, request, jsonify, session, redirect, url_for, flash
from flask_login import login_required, current_user

from models import (
    db, MarketplaceItem, VendorProfile, Order, OrderItem, OrderStatus,
    PLATFORM_COMMISSION_PERCENT,
)
from events import publish
from payment_utils import create_order as create_razorpay_order, verify_payment_signature

cart_bp = Blueprint("cart", __name__)

CART_SESSION_KEY = "cart"  # list of {"item_id": int, "quantity": int, "scheduled_for": iso str|None}


def _get_cart():
    return session.setdefault(CART_SESSION_KEY, [])


@cart_bp.route("/cart")
def view_cart():
    cart_lines = _get_cart()
    resolved = []
    subtotal = 0
    for line in cart_lines:
        item = MarketplaceItem.query.get(line["item_id"])
        if not item or not item.is_active:
            continue
        line_total = item.price_paise * line["quantity"]
        subtotal += line_total
        resolved.append({"item": item, "quantity": line["quantity"],
                          "scheduled_for": line.get("scheduled_for"), "line_total": line_total})

    fee = round(subtotal * PLATFORM_COMMISSION_PERCENT / 100)
    return render_template("cart.html", lines=resolved, subtotal=subtotal,
                            fee=fee, total=subtotal + 0,  # customer pays subtotal; fee is split out of it
                            commission_percent=PLATFORM_COMMISSION_PERCENT)


@cart_bp.route("/cart/add", methods=["POST"])
def add_to_cart():
    body = request.json or {}
    item_id = body.get("item_id")
    quantity = max(1, int(body.get("quantity", 1)))
    scheduled_for = body.get("scheduled_for")  # ISO datetime string from the booking widget

    item = MarketplaceItem.query.get(item_id)
    if not item or not item.is_active:
        return jsonify({"ok": False, "error": "This listing is no longer available."}), 404
    if not item.in_stock:
        return jsonify({"ok": False, "error": "This item is currently out of stock."}), 400

    cart = _get_cart()
    for line in cart:
        if line["item_id"] == item_id and line.get("scheduled_for") == scheduled_for:
            line["quantity"] += quantity
            break
    else:
        cart.append({"item_id": item_id, "quantity": quantity, "scheduled_for": scheduled_for})

    session[CART_SESSION_KEY] = cart
    session.modified = True
    return jsonify({"ok": True, "cart_count": sum(l["quantity"] for l in cart)})


@cart_bp.route("/cart/remove", methods=["POST"])
def remove_from_cart():
    body = request.json or {}
    item_id = body.get("item_id")
    cart = [l for l in _get_cart() if l["item_id"] != item_id]
    session[CART_SESSION_KEY] = cart
    session.modified = True
    return jsonify({"ok": True, "cart_count": sum(l["quantity"] for l in cart)})


def _cart_subtotal_paise(cart_lines):
    subtotal = 0
    for line in cart_lines:
        item = MarketplaceItem.query.get(line["item_id"])
        if not item or not item.is_active:
            continue
        subtotal += item.price_paise * line["quantity"]
    return subtotal


@cart_bp.route("/checkout/create-razorpay-order", methods=["POST"])
@login_required
def create_checkout_payment_order():
    """Step 1 of real payment: ask Razorpay to open an order for the
    current cart total. The browser uses the returned order_id to launch
    Razorpay's checkout modal — no amount is ever trusted from the client."""
    cart_lines = _get_cart()
    subtotal = _cart_subtotal_paise(cart_lines)
    if subtotal <= 0:
        return jsonify({"ok": False, "error": "Your cart is empty."}), 400

    try:
        rp_order = create_razorpay_order(
            amount_paise=subtotal,
            receipt=f"user{current_user.id}-{datetime.utcnow().timestamp():.0f}",
            notes={"customer_id": str(current_user.id)},
        )
    except RuntimeError as e:
        return jsonify({"ok": False, "error": str(e)}), 503

    return jsonify({"ok": True, **rp_order,
                     "customer_name": current_user.name, "customer_email": current_user.email or "",
                     "customer_phone": current_user.phone or ""})


@cart_bp.route("/checkout", methods=["GET", "POST"])
@login_required
def checkout():
    cart_lines = _get_cart()
    if not cart_lines:
        flash("Your cart is empty.", "error")
        return redirect(url_for("marketplace.directory"))

    if request.method == "GET":
        resolved, subtotal = [], 0
        for line in cart_lines:
            item = MarketplaceItem.query.get(line["item_id"])
            if not item:
                continue
            line_total = item.price_paise * line["quantity"]
            subtotal += line_total
            resolved.append({"item": item, "quantity": line["quantity"], "line_total": line_total})
        fee = round(subtotal * PLATFORM_COMMISSION_PERCENT / 100)
        return render_template("checkout.html", lines=resolved, subtotal=subtotal, fee=fee,
                                commission_percent=PLATFORM_COMMISSION_PERCENT)

    # POST — finalize the order only after a real Razorpay payment has been
    # captured client-side and its signature verifies server-side.
    razorpay_order_id = request.form.get("razorpay_order_id", "")
    razorpay_payment_id = request.form.get("razorpay_payment_id", "")
    razorpay_signature = request.form.get("razorpay_signature", "")

    if not verify_payment_signature(razorpay_order_id, razorpay_payment_id, razorpay_signature):
        flash("We couldn't verify your payment. No booking was created and you have not been charged twice — please try again.", "error")
        return redirect(url_for("cart.checkout"))

    order = Order(customer_id=current_user.id, status=OrderStatus.PENDING.value,
                   razorpay_order_id=razorpay_order_id, razorpay_payment_id=razorpay_payment_id,
                   payment_status="PAID")
    db.session.add(order)
    db.session.flush()

    subtotal_paise = 0
    for line in cart_lines:
        item = MarketplaceItem.query.get(line["item_id"])
        if not item or not item.is_active:
            continue
        qty = line["quantity"]

        if item.stock_qty is not None:
            qty = min(qty, item.stock_qty)
            if qty <= 0:
                continue
            item.stock_qty -= qty

        line_total = item.price_paise * qty
        fee = round(line_total * PLATFORM_COMMISSION_PERCENT / 100)
        payout = line_total - fee
        subtotal_paise += line_total

        scheduled_for = None
        if line.get("scheduled_for"):
            try:
                scheduled_for = datetime.fromisoformat(line["scheduled_for"])
            except ValueError:
                scheduled_for = None

        db.session.add(OrderItem(
            order_id=order.id, item_id=item.id, vendor_id=item.vendor_id,
            quantity=qty, unit_price_paise=item.price_paise, scheduled_for=scheduled_for,
            vendor_payout_paise=payout, platform_fee_paise=fee,
        ))

    order.subtotal_paise = subtotal_paise
    order.platform_fee_paise = round(subtotal_paise * PLATFORM_COMMISSION_PERCENT / 100)
    order.total_paise = subtotal_paise
    order.status = OrderStatus.CONFIRMED.value  # escrow: funds committed, held pending fulfillment

    db.session.commit()
    session[CART_SESSION_KEY] = []
    session.modified = True

    publish("order_confirmed", {"order_id": order.id, "customer_id": current_user.id,
                                 "total_rupees": order.total_rupees})

    flash("Booking confirmed! Funds are held in escrow until the job is marked complete.", "success")
    return redirect(url_for("cart.bookings"))


@cart_bp.route("/bookings")
@login_required
def bookings():
    orders = Order.query.filter_by(customer_id=current_user.id).order_by(Order.created_at.desc()).all()
    return render_template("bookings.html", orders=orders)


@cart_bp.route("/order/<int:order_id>/advance", methods=["POST"])
@login_required
def advance_order(order_id):
    """Customer moves an order through its fulfillment states. Reaching COMPLETED
    releases escrow: each line's vendor_payout is credited to the vendor's wallet."""
    order = Order.query.get_or_404(order_id)
    if order.customer_id != current_user.id:
        return jsonify({"ok": False, "error": "Not your order."}), 403

    transitions = {
        OrderStatus.CONFIRMED.value: OrderStatus.IN_PROGRESS.value,
        OrderStatus.IN_PROGRESS.value: OrderStatus.COMPLETED.value,
    }
    next_status = transitions.get(order.status)
    if not next_status:
        return jsonify({"ok": False, "error": "This order can't be advanced further."}), 400

    order.status = next_status
    if next_status == OrderStatus.COMPLETED.value:
        for line in order.lines:
            vendor = VendorProfile.query.get(line.vendor_id)
            if vendor:
                vendor.wallet_balance_paise += line.vendor_payout_paise
        order.status = OrderStatus.PAID_OUT.value  # payout releases automatically on completion

    db.session.commit()
    publish("order_status_changed", {"order_id": order.id, "status": order.status})
    return jsonify({"ok": True, "status": order.status})


@cart_bp.route("/order/<int:order_id>/cancel", methods=["POST"])
@login_required
def cancel_order(order_id):
    order = Order.query.get_or_404(order_id)
    if order.customer_id != current_user.id:
        return jsonify({"ok": False, "error": "Not your order."}), 403
    if order.status in (OrderStatus.COMPLETED.value, OrderStatus.PAID_OUT.value, OrderStatus.CANCELLED.value):
        return jsonify({"ok": False, "error": "This order can no longer be cancelled."}), 400

    order.status = OrderStatus.CANCELLED.value
    db.session.commit()
    publish("order_status_changed", {"order_id": order.id, "status": order.status})
    return jsonify({"ok": True, "status": order.status})
