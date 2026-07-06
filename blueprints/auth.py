"""
blueprints/auth.py — Registration, password login, and Firebase-backed
social/phone authentication.

Real auth architecture:
  Google, Facebook, and Phone-OTP sign-in all happen CLIENT-SIDE via the
  Firebase Web SDK (see static/js/firebase-auth.js). Firebase itself talks
  to Google's OAuth servers and to a real SMS carrier for OTP delivery —
  nothing here simulates that. The browser ends up holding a signed Firebase
  ID token, which it POSTs once to /auth/firebase-session below. This route
  verifies that token's signature against Google's public certificates
  (via google-auth), confirms it was issued for THIS Firebase project, and
  only then creates/loads the matching user and starts a server session.
  A forged or expired token is rejected at that verification step.
"""
import re
import secrets

from flask import Blueprint, current_app, render_template, request, redirect, url_for, flash, jsonify
from flask_login import login_user, logout_user, login_required, current_user
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token

from models import db, User, VendorProfile, UserRole, SERVICE_CATEGORIES

auth_bp = Blueprint("auth", __name__)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^[6-9]\d{9}$")  # Indian 10-digit mobile pattern

_google_request = google_requests.Request()


def _valid_email(v):
    return bool(v) and bool(EMAIL_RE.match(v.strip()))


def _valid_phone(v):
    return bool(v) and bool(PHONE_RE.match(v.strip()))


def _normalize_indian_phone(raw):
    """Firebase returns phone numbers in E.164 (+91XXXXXXXXXX). We store the
    bare 10-digit national number to stay consistent with the rest of the app."""
    if not raw:
        return None
    digits = re.sub(r"\D", "", raw)
    if len(digits) > 10:
        digits = digits[-10:]
    return digits if PHONE_RE.match(digits) else None


# ---------------------------------------------------------------------------
# Registration (email/password — used for full vendor onboarding, which needs
# a category/coverage form Firebase's social popups can't collect)
# ---------------------------------------------------------------------------

@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return render_template("register.html", categories=SERVICE_CATEGORIES)

    data = request.form
    role = data.get("role", UserRole.CUSTOMER.value)
    name = (data.get("name") or "").strip()
    email = (data.get("email") or "").strip().lower() or None
    phone = (data.get("phone") or "").strip() or None
    password = data.get("password") or ""

    errors = []
    if not name or len(name) < 2:
        errors.append("Please enter your full name.")
    if role not in [r.value for r in UserRole] or role == UserRole.ADMIN.value:
        errors.append("Invalid account type.")
    if email and not _valid_email(email):
        errors.append("That email address doesn't look valid.")
    if phone and not _valid_phone(phone):
        errors.append("Enter a valid 10-digit Indian mobile number.")
    if not email and not phone:
        errors.append("Provide at least an email or a phone number.")
    if len(password) < 8:
        errors.append("Password must be at least 8 characters.")

    if email and User.query.filter_by(email=email).first():
        errors.append("An account with that email already exists.")
    if phone and User.query.filter_by(phone=phone).first():
        errors.append("An account with that phone number already exists.")

    category = (data.get("category") or "").strip()
    if role in (UserRole.WORKER.value, UserRole.BUSINESS.value):
        if category not in SERVICE_CATEGORIES:
            errors.append("Please select a valid service category.")

    if errors:
        for e in errors:
            flash(e, "error")
        return render_template("register.html", categories=SERVICE_CATEGORIES, form=data), 400

    user = User(name=name, email=email, phone=phone, role=role)
    user.set_password(password)
    db.session.add(user)
    db.session.flush()

    if role in (UserRole.WORKER.value, UserRole.BUSINESS.value):
        vendor = VendorProfile(
            user_id=user.id,
            category=category,
            operating_radius_km=int(data.get("operating_radius_km") or 10),
            route_start=(data.get("route_start") or "").strip() or None,
            route_end=(data.get("route_end") or "").strip() or None,
            coverage_area=(data.get("coverage_area") or "").strip() or None,
        )
        db.session.add(vendor)

    db.session.commit()
    login_user(user)
    flash(f"Welcome to the marketplace, {user.name.split(' ')[0]}!", "success")

    if role in (UserRole.WORKER.value, UserRole.BUSINESS.value):
        return redirect(url_for("vendor.dashboard"))
    return redirect(url_for("marketplace.home"))


# ---------------------------------------------------------------------------
# Password login
# ---------------------------------------------------------------------------

@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("login.html")

    identifier = (request.form.get("identifier") or "").strip().lower()
    password = request.form.get("password") or ""

    user = User.query.filter(
        (User.email == identifier) | (User.phone == identifier)
    ).first()

    if not user or not user.check_password(password):
        flash("Those credentials don't match our records.", "error")
        return render_template("login.html"), 401

    login_user(user)
    flash(f"Welcome back, {user.name.split(' ')[0]}.", "success")

    if user.role == UserRole.ADMIN.value:
        return redirect(url_for("admin.dashboard"))
    if user.role in (UserRole.WORKER.value, UserRole.BUSINESS.value):
        return redirect(url_for("vendor.dashboard"))
    return redirect(url_for("marketplace.home"))


@auth_bp.route("/logout")
@login_required
def logout():
    logout_user()
    flash("You've been signed out.", "success")
    return redirect(url_for("marketplace.home"))


# ---------------------------------------------------------------------------
# Firebase session bridge — Google, Facebook, and Phone-OTP all land here.
# ---------------------------------------------------------------------------

@auth_bp.route("/auth/firebase-session", methods=["POST"])
def firebase_session():
    body = request.get_json(silent=True) or {}
    token = body.get("id_token")
    if not token:
        return jsonify({"ok": False, "error": "Missing authentication token."}), 400

    project_id = current_app.config.get("FIREBASE_PROJECT_ID")
    try:
        claims = google_id_token.verify_firebase_token(
            token, _google_request, audience=project_id
        )
    except ValueError:
        # Signature invalid, token expired, or wrong project — always reject.
        return jsonify({"ok": False, "error": "Could not verify your sign-in. Please try again."}), 401

    if not claims:
        return jsonify({"ok": False, "error": "Could not verify your sign-in. Please try again."}), 401

    firebase_uid = claims.get("user_id") or claims.get("sub")
    email = (claims.get("email") or "").strip().lower() or None
    phone_e164 = claims.get("phone_number")
    phone = _normalize_indian_phone(phone_e164)
    name = (claims.get("name") or "").strip()
    avatar_url = claims.get("picture")
    provider = (claims.get("firebase", {}) or {}).get("sign_in_provider", "firebase")
    if "google" in provider:
        provider = "google"
    elif "facebook" in provider:
        provider = "facebook"
    elif "phone" in provider:
        provider = "phone"

    if not email and not phone:
        return jsonify({"ok": False, "error": "That sign-in method didn't return an email or phone number."}), 400

    # 1. Match on firebase_uid first (returning user via this exact method)
    user = User.query.filter_by(firebase_uid=firebase_uid).first()

    # 2. Otherwise match on email/phone so a customer who registered with
    #    password can also sign in with Google using the same email, etc.
    if not user and email:
        user = User.query.filter_by(email=email).first()
    if not user and phone:
        user = User.query.filter_by(phone=phone).first()

    is_new_user = False
    if not user:
        is_new_user = True
        user = User(
            name=name or (email.split("@")[0] if email else f"User {phone}"),
            email=email,
            phone=phone,
            role=UserRole.CUSTOMER.value,
            oauth_provider=provider,
        )
        user.set_password(secrets.token_hex(16))  # unusable random password; user signs in via Firebase
        db.session.add(user)

    user.firebase_uid = firebase_uid
    if avatar_url:
        user.avatar_url = avatar_url
    if phone and not user.phone:
        user.phone = phone
    if phone:
        user.phone_verified = True
    if email:
        user.email_verified = True
    db.session.commit()

    login_user(user)
    flash(f"{'Welcome' if is_new_user else 'Welcome back'}, {user.name.split(' ')[0]}!", "success")

    if user.role == UserRole.ADMIN.value:
        redirect_url = url_for("admin.dashboard")
    elif user.role in (UserRole.WORKER.value, UserRole.BUSINESS.value):
        redirect_url = url_for("vendor.dashboard")
    else:
        redirect_url = url_for("marketplace.home")

    return jsonify({"ok": True, "redirect": redirect_url, "new_user": is_new_user})
