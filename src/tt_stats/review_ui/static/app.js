/* PingPongStats Local Corrections UI client helpers.
   Strict CSP: external script only, zero innerHTML usage. */

(function () {
  "use strict";

  const THEME_KEY = "pps-review-theme";
  const root = document.documentElement;

  function resolveInitialTheme() {
    try {
      const saved = window.localStorage.getItem(THEME_KEY);
      if (saved === "light" || saved === "dark") {
        return saved;
      }
    } catch (_err) {
      // Ignore storage errors in restricted contexts.
    }
    if (
      window.matchMedia &&
      window.matchMedia("(prefers-color-scheme: dark)").matches
    ) {
      return "dark";
    }
    return "light";
  }

  function applyTheme(theme) {
    root.setAttribute("data-theme", theme);
    const btn = document.getElementById("theme-toggle");
    if (btn) {
      const isDark = theme === "dark";
      btn.setAttribute("aria-pressed", isDark ? "true" : "false");
      btn.textContent = isDark ? "Light mode" : "Dark mode";
    }
  }

  applyTheme(resolveInitialTheme());

  document.addEventListener("DOMContentLoaded", function () {
    const toggleBtn = document.getElementById("theme-toggle");
    if (toggleBtn) {
      applyTheme(root.getAttribute("data-theme") || "light");
      toggleBtn.addEventListener("click", function () {
        const next =
          root.getAttribute("data-theme") === "dark" ? "light" : "dark";
        applyTheme(next);
        try {
          window.localStorage.setItem(THEME_KEY, next);
        } catch (_err) {
          // Ignore storage errors.
        }
      });
    }

    const copyButtons = document.querySelectorAll("[data-copy]");
    copyButtons.forEach(function (btn) {
      btn.addEventListener("click", function () {
        const text = btn.getAttribute("data-copy") || "";
        if (!text || !navigator.clipboard) {
          return;
        }
        const orig = btn.textContent;
        navigator.clipboard
          .writeText(text)
          .then(function () {
            btn.textContent = "Copied!";
            window.setTimeout(function () {
              btn.textContent = orig;
            }, 1400);
          })
          .catch(function () {
            // Clipboard unavailable; leave button label as-is.
          });
      });
    });
  });
})();
