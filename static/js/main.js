/**
 * main.js — shared front-end behaviors: cart, SOS, view toggles, live updates.
 */

// ---------------------------------------------------------------------------
// Cart
// ---------------------------------------------------------------------------
async function addToCart(itemId, quantity = 1, scheduledFor = null) {
  const btn = event ? event.currentTarget : null;
  const original = btn ? btn.innerHTML : null;
  if (btn) { btn.disabled = true; btn.innerHTML = "Adding…"; }

  try {
    const res = await fetch("/cart/add", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ item_id: itemId, quantity, scheduled_for: scheduledFor }),
    });
    const data = await res.json();
    if (!data.ok) { showToast(data.error || "Couldn't add that to your cart.", "error"); return; }

    const badge = document.querySelector(".cart-badge");
    if (badge) badge.textContent = data.cart_count;
    showToast("Added to cart.", "success");
  } catch (e) {
    showToast("Network error — please try again.", "error");
  } finally {
    if (btn) { btn.disabled = false; btn.innerHTML = original; }
  }
}

async function removeFromCart(itemId) {
  const res = await fetch("/cart/remove", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ item_id: itemId }),
  });
  const data = await res.json();
  if (data.ok) window.location.reload();
}

// ---------------------------------------------------------------------------
// Toast (lightweight, no dependency)
// ---------------------------------------------------------------------------
function showToast(message, kind = "success") {
  let host = document.getElementById("toast-host");
  if (!host) {
    host = document.createElement("div");
    host.id = "toast-host";
    host.style.cssText = "position:fixed;bottom:24px;right:24px;z-index:999;display:flex;flex-direction:column;gap:8px;";
    document.body.appendChild(host);
  }
  const el = document.createElement("div");
  el.className = `flash flash-${kind === "error" ? "error" : "success"}`;
  el.style.cssText = "box-shadow:0 8px 30px rgba(0,0,0,0.4);animation:toast-in 0.25s ease-out;";
  el.textContent = message;
  host.appendChild(el);
  setTimeout(() => { el.style.opacity = "0"; el.style.transition = "opacity 0.3s"; setTimeout(() => el.remove(), 300); }, 3200);
}
const style = document.createElement("style");
style.textContent = "@keyframes toast-in{from{transform:translateY(8px);opacity:0}to{transform:translateY(0);opacity:1}}";
document.head.appendChild(style);

// ---------------------------------------------------------------------------
// Category slider + search + grid/list toggle (marketplace directory)
// ---------------------------------------------------------------------------
function setView(mode) {
  const grid = document.getElementById("item-grid");
  if (!grid) return;
  grid.classList.toggle("list-view", mode === "list");
  document.querySelectorAll(".view-toggle button").forEach((b) => b.classList.toggle("active", b.dataset.view === mode));
  localStorage.setItem("hp_view", mode);
}
document.addEventListener("DOMContentLoaded", () => {
  const saved = localStorage.getItem("hp_view");
  if (saved) setView(saved);
});

// ---------------------------------------------------------------------------
// Emergency SOS
// ---------------------------------------------------------------------------
function triggerSOS() {
  const confirmMsg = document.documentElement.lang === "hi"
    ? "अपनी लाइव लोकेशन के साथ आपातकालीन अलर्ट भेजें?"
    : "Send an emergency alert with your live location?";
  if (!confirm(confirmMsg)) return;

  if (!navigator.geolocation) {
    showToast("Location services aren't available on this device.", "error");
    return;
  }
  navigator.geolocation.getCurrentPosition(
    async (pos) => {
      const res = await fetch("/sos", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          latitude: pos.coords.latitude, longitude: pos.coords.longitude,
          message: "Emergency SOS triggered from app",
        }),
      });
      const data = await res.json();
      if (data.ok) showToast("Alert sent. Local helpline nodes have been notified.", "success");
      else showToast(data.error || "Could not send alert.", "error");
    },
    () => showToast("Location access was denied — SOS needs it to dispatch help.", "error"),
    { enableHighAccuracy: true, timeout: 8000 }
  );
}

// ---------------------------------------------------------------------------
// Live updates via Server-Sent Events
// ---------------------------------------------------------------------------
function connectLiveStream(onEvent) {
  try {
    const source = new EventSource("/stream");
    source.onmessage = (e) => {
      try { onEvent(JSON.parse(e.data)); } catch (err) { /* ignore malformed */ }
    };
    source.onerror = () => { source.close(); setTimeout(() => connectLiveStream(onEvent), 4000); };
    return source;
  } catch (e) { return null; }
}

// ---------------------------------------------------------------------------
// Exit-intent capture on the checkout / cart page
// ---------------------------------------------------------------------------
function enableExitIntent(modalId) {
  let shown = false;
  document.addEventListener("mouseleave", (e) => {
    if (shown || e.clientY > 40) return;
    const modal = document.getElementById(modalId);
    if (!modal) return;
    shown = true;
    modal.style.display = "flex";
  });
}
function dismissModal(modalId) {
  const modal = document.getElementById(modalId);
  if (modal) modal.style.display = "none";
}
