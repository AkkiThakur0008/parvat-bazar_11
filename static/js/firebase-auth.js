/**
 * static/js/firebase-auth.js
 *
 * Real authentication via the Firebase Web SDK. No mock screens, no demo
 * OTP codes — Google/Facebook popups go to the real provider, and phone
 * OTP is delivered by a real SMS carrier through Firebase.
 *
 * Flow for every method:
 *   1. Firebase authenticates the user client-side.
 *   2. We read the signed Firebase ID token off the resulting user.
 *   3. We POST that token once to /auth/firebase-session.
 *   4. The Flask backend verifies the token's signature server-side
 *      (see blueprints/auth.py) before it ever creates a session —
 *      the browser cannot forge a login by calling that endpoint directly.
 */

(function () {
  const cfg = window.__FIREBASE_CONFIG__;
  if (!cfg || !cfg.apiKey) {
    console.warn("Firebase config missing — social/phone login is disabled until FIREBASE_* env vars are set.");
    return;
  }

  firebase.initializeApp(cfg);
  const auth = firebase.auth();

  let confirmationResult = null;
  let recaptchaVerifier = null;

  async function completeSignIn(firebaseUser) {
    const idToken = await firebaseUser.getIdToken();
    const res = await fetch("/auth/firebase-session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id_token: idToken }),
    });
    const data = await res.json();
    if (data.ok) {
      window.location.href = data.redirect;
    } else {
      throw new Error(data.error || "Sign-in failed.");
    }
    return data;
  }

  window.ParvatAuth = {
    async signInWithGoogle() {
      const provider = new firebase.auth.GoogleAuthProvider();
      const result = await auth.signInWithPopup(provider);
      return completeSignIn(result.user);
    },

    async signInWithFacebook() {
      const provider = new firebase.auth.FacebookAuthProvider();
      const result = await auth.signInWithPopup(provider);
      return completeSignIn(result.user);
    },

    /** Renders an invisible reCAPTCHA bound to `containerId`. Call once
     *  before the first sendPhoneOtp() on a given page. */
    initRecaptcha(containerId) {
      if (recaptchaVerifier) return recaptchaVerifier;
      recaptchaVerifier = new firebase.auth.RecaptchaVerifier(containerId, {
        size: "invisible",
      });
      return recaptchaVerifier;
    },

    /** `nationalNumber` is a bare 10-digit Indian mobile number. */
    async sendPhoneOtp(nationalNumber, containerId) {
      const verifier = this.initRecaptcha(containerId);
      const e164 = "+91" + nationalNumber;
      confirmationResult = await auth.signInWithPhoneNumber(e164, verifier);
      return true;
    },

    async confirmPhoneOtp(code) {
      if (!confirmationResult) {
        throw new Error("Request a fresh code before verifying.");
      }
      const result = await confirmationResult.confirm(code);
      return completeSignIn(result.user);
    },

    resetPhoneFlow() {
      confirmationResult = null;
      if (recaptchaVerifier) {
        recaptchaVerifier.clear();
        recaptchaVerifier = null;
      }
    },
  };
})();
