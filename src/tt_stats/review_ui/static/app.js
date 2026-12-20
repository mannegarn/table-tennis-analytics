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

  // After a failed save the server sends back what was typed (#form-restore,
  // from server memory only). Put it back into the same form, open that form,
  // and scroll to it, so nothing has to be typed again.
  function pathOf(url) {
    try {
      return new URL(url, window.location.href).pathname;
    } catch (_err) {
      return "";
    }
  }

  function namedFields(form) {
    return Array.prototype.filter.call(form.elements, function (el) {
      return (
        el.name &&
        el.name !== "_csrf" &&
        el.name !== "next" &&
        el.tagName !== "BUTTON" &&
        el.type !== "submit"
      );
    });
  }

  function restoreFailedForm() {
    const box = document.getElementById("form-restore");
    if (!box) {
      return;
    }
    const action = box.getAttribute("data-action") || "";
    const sent = {};
    box.querySelectorAll("input[data-name]").forEach(function (inp) {
      const name = inp.getAttribute("data-name") || "";
      (sent[name] = sent[name] || []).push(inp.value);
    });
    box.remove();

    function postsToAction(form) {
      if (pathOf(form.getAttribute("action") || "") === action) {
        return true;
      }
      return Array.prototype.some.call(
        form.querySelectorAll("[formaction]"),
        function (btn) {
          return pathOf(btn.getAttribute("formaction") || "") === action;
        }
      );
    }

    // The row's hidden IDs must match what was sent. The server leaves out
    // date-like values, so a hidden field it did not send back is skipped,
    // but at least one hidden ID has to match.
    function sameRow(form) {
      let matched = 0;
      const ok = namedFields(form).every(function (el) {
        if (el.type !== "hidden") {
          return true;
        }
        const vals = sent[el.name];
        if (vals === undefined) {
          return true;
        }
        if (vals.indexOf(el.value) === -1) {
          return false;
        }
        matched += 1;
        return true;
      });
      return ok && matched > 0;
    }

    const matches = Array.prototype.filter.call(
      document.querySelectorAll('form[method="post"]'),
      function (form) {
        return postsToAction(form) && sameRow(form);
      }
    );
    if (matches.length !== 1) {
      // Not found, or not sure which form: leave the page as it is.
      return;
    }
    const form = matches[0];

    const used = {};
    namedFields(form).forEach(function (el) {
      if (el.type === "hidden") {
        return;
      }
      const vals = sent[el.name] || [];
      if (el.type === "checkbox" || el.type === "radio") {
        el.checked = vals.indexOf(el.value) !== -1;
        return;
      }
      const i = used[el.name] || 0;
      used[el.name] = i + 1;
      if (i < vals.length) {
        el.value = vals[i];
      }
    });

    let details = form.closest("details");
    while (details) {
      details.open = true;
      details = details.parentElement
        ? details.parentElement.closest("details")
        : null;
    }

    form.classList.add("has-error");
    const flashText = document.querySelector(".flash-banner .flash-message");
    if (flashText) {
      const note = document.createElement("p");
      note.className = "form-error-msg";
      note.textContent = "Not saved: " + flashText.textContent;
      form.insertBefore(note, form.firstChild);
    }
    form.scrollIntoView({ block: "center" });
    const first = namedFields(form).find(function (el) {
      return el.type !== "hidden" && !el.disabled;
    });
    if (first) {
      first.focus({ preventScroll: true });
    }
  }

  // At phone size each table row is shown as a card (style.css). Copy each
  // column name onto its cells so every value keeps its label there.
  function labelTableCells() {
    document.querySelectorAll("table.data-table").forEach(function (table) {
      const heads = Array.prototype.map.call(
        table.querySelectorAll("thead th"),
        function (th) {
          return (th.textContent || "").trim();
        }
      );
      if (heads.length === 0) {
        return;
      }
      table.querySelectorAll("tbody tr").forEach(function (tr) {
        Array.prototype.forEach.call(tr.children, function (cell, i) {
          if (cell.tagName === "TD") {
            cell.setAttribute("data-label", heads[i] || "");
          }
        });
      });
      table.classList.add("has-labels");
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    labelTableCells();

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

    restoreFailedForm();

    // Saving state: a save can take a second, so show it and block a second
    // click (no double save). Buttons are not disabled, because a disabled
    // submit button drops its name=value (for example action_type) from the form.
    document.querySelectorAll('form[method="post"]').forEach(function (form) {
      form.addEventListener("submit", function (event) {
        if (form.getAttribute("data-busy") === "1") {
          event.preventDefault();
          return;
        }
        form.setAttribute("data-busy", "1");
        const btn = event.submitter;
        if (btn && btn.tagName === "BUTTON") {
          btn.setAttribute("data-label", btn.textContent || "");
          btn.textContent = "Saving...";
          btn.classList.add("is-busy");
        }
      });
    });
    // Back button can restore a page from cache with "Saving..." still shown.
    window.addEventListener("pageshow", function () {
      document.querySelectorAll('form[data-busy="1"]').forEach(function (form) {
        form.removeAttribute("data-busy");
      });
      document.querySelectorAll("button.is-busy").forEach(function (btn) {
        btn.textContent = btn.getAttribute("data-label") || btn.textContent;
        btn.classList.remove("is-busy");
      });
    });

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
            btn.textContent = "Copied";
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
