/**
 * i18n.js — fully decoupled client-side language switcher.
 * Dictionaries live in /static/data/lang_{code}.json. Swapping language never
 * triggers a server round-trip or page reload: every element tagged
 * data-i18n="key" (text content) or data-i18n-placeholder="key" (inputs) is
 * updated in place, and the choice is remembered in localStorage.
 */
(function () {
  const SUPPORTED = ["en", "hi"];
  const cache = {};

  async function loadDict(lang) {
    if (cache[lang]) return cache[lang];
    const res = await fetch(`/static/data/lang_${lang}.json`);
    const dict = await res.json();
    cache[lang] = dict;
    return dict;
  }

  function applyDict(dict) {
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      const key = el.getAttribute("data-i18n");
      if (dict[key]) el.textContent = dict[key];
    });
    document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
      const key = el.getAttribute("data-i18n-placeholder");
      if (dict[key]) el.setAttribute("placeholder", dict[key]);
    });
  }

  function updateToggleUI(lang) {
    document.querySelectorAll(".lang-toggle button").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.lang === lang);
    });
    document.documentElement.setAttribute("lang", lang);
  }

  async function setLanguage(lang) {
    if (!SUPPORTED.includes(lang)) lang = "en";
    const dict = await loadDict(lang);
    applyDict(dict);
    updateToggleUI(lang);
    localStorage.setItem("hp_lang", lang);
  }

  document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll(".lang-toggle button").forEach((btn) => {
      btn.addEventListener("click", () => setLanguage(btn.dataset.lang));
    });
    const saved = localStorage.getItem("hp_lang") || "en";
    setLanguage(saved);
  });

  window.HP_i18n = { setLanguage };
})();
