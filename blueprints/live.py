"""
blueprints/live.py — Emergency SOS capture + the shared Server-Sent Events stream.

SOS SCOPE NOTE: this logs geo-coordinates and raises a flag visible on the
admin console immediately (as required). It does NOT dispatch to a real
emergency service — that requires an official integration with local police/
medical helpline infrastructure, which is a separate contractual integration
outside this codebase's current scope.
"""
from flask import Blueprint, request, jsonify, Response
from flask_login import current_user

from models import db, SOSAlert
from events import publish, subscribe, sse_stream

live_bp = Blueprint("live", __name__)


@live_bp.route("/sos", methods=["POST"])
def trigger_sos():
    body = request.json or {}
    try:
        lat = float(body.get("latitude"))
        lng = float(body.get("longitude"))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Location coordinates are required."}), 400

    message = (body.get("message") or "").strip()[:300]
    user_id = current_user.id if current_user.is_authenticated else None

    alert = SOSAlert(user_id=user_id, latitude=lat, longitude=lng, message=message)
    db.session.add(alert)
    db.session.commit()

    publish("sos_alert", {
        "alert_id": alert.id, "latitude": lat, "longitude": lng,
        "message": message, "user_name": current_user.name if current_user.is_authenticated else "Guest",
    })
    return jsonify({"ok": True, "alert_id": alert.id})


@live_bp.route("/stream")
def stream():
    """Single shared SSE channel. Client-side JS filters events by `type`
    (order_status_changed / order_confirmed / sos_alert) based on which page
    it's running on."""
    q = subscribe()
    return Response(sse_stream(q), mimetype="text/event-stream",
                     headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
