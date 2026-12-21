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

    // Fields that got a value back. A Save all form's fields sit in the
    // table rows (form attribute), so open and scroll to those, not the form.
    const restored = [];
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
        restored.push(el);
      }
    });

    function openDetails(el) {
      let details = el.closest("details");
      while (details) {
        details.open = true;
        details = details.parentElement
          ? details.parentElement.closest("details")
          : null;
      }
    }
    openDetails(form);
    restored.forEach(openDetails);

    form.classList.add("has-error");
    const flashText = document.querySelector(".flash-banner .flash-message");
    // The Save all bar already says "Not saved"; the full list stays at the
    // top, so the sticky bar does not grow over the page.
    if (flashText && !form.closest("[data-save-bar]")) {
      const note = document.createElement("p");
      note.className = "form-error-msg";
      note.textContent = "Not saved: " + (flashText.textContent || "").trim();
      form.insertBefore(note, form.firstChild);
    }
    const first =
      restored[0] ||
      namedFields(form).find(function (el) {
        return el.type !== "hidden" && !el.disabled;
      });
    (first || form).scrollIntoView({ block: "center" });
    if (first) {
      first.focus({ preventScroll: true });
    }
  }

  // Save all bar: count the players whose fields differ from what the page
  // loaded with. Grey = nothing to save, amber = unsaved, green = saved,
  // red = the last save failed (kept until you change something).
  function setupSaveBar() {
    const bar = document.querySelector("[data-save-bar]");
    if (!bar) {
      return;
    }
    const form = bar.querySelector("form");
    const status = bar.querySelector("[data-save-status]");
    const btn = bar.querySelector('button[type="submit"]');
    if (!form || !status || !btn) {
      return;
    }
    const startText = (status.textContent || "").trim();
    let showError = bar.classList.contains("is-error");
    let submitting = false;
    let dirtyCount = 0;

    function loadedValue(el) {
      if (el.tagName === "SELECT") {
        const opt =
          Array.prototype.find.call(el.options, function (o) {
            return o.defaultSelected;
          }) || el.options[0];
        return opt ? opt.value : "";
      }
      return el.defaultValue;
    }

    function update() {
      const rows = new Set();
      Array.prototype.forEach.call(form.elements, function (el) {
        if (
          !el.name ||
          el.type === "hidden" ||
          el.tagName === "BUTTON" ||
          el.value === loadedValue(el)
        ) {
          return;
        }
        rows.add(el.closest("tr") || el);
      });
      document.querySelectorAll("tr.row-dirty").forEach(function (tr) {
        if (!rows.has(tr)) {
          tr.classList.remove("row-dirty");
        }
      });
      rows.forEach(function (row) {
        row.classList.add("row-dirty");
      });
      dirtyCount = rows.size;
      const players = dirtyCount + (dirtyCount === 1 ? " player" : " players");

      // After a failed save keep the server's text and allow a retry.
      if (showError) {
        btn.disabled = false;
        btn.textContent = "Save all changes";
        return;
      }
      if (dirtyCount > 0) {
        bar.classList.remove("is-saved", "is-error");
        bar.classList.add("is-dirty");
        status.textContent = players + " changed, not saved yet.";
        btn.disabled = false;
        btn.textContent = "Save all changes (" + dirtyCount + ")";
      } else {
        bar.classList.remove("is-dirty");
        status.textContent = startText;
        btn.disabled = true;
        btn.textContent = "Save all changes";
      }
    }

    function onEdit(event) {
      const el = event.target;
      if (el && el.form === form) {
        showError = false;
        bar.classList.remove("is-error");
        update();
      }
    }
    document.addEventListener("input", onEdit);
    document.addEventListener("change", onEdit);
    // Another form's button (Undo, Assign ITTF ID) would reload the page and
    // lose unsaved changes, so ask first. This runs in the capture phase,
    // before the saving-state handler, so "Cancel" leaves that form usable.
    document.addEventListener(
      "submit",
      function (event) {
        if (event.target === form) {
          submitting = true;
          return;
        }
        if (dirtyCount === 0) {
          return;
        }
        const players = dirtyCount + (dirtyCount === 1 ? " player" : " players");
        if (
          window.confirm(
            "Changes for " + players + " are not saved yet and will be lost. Continue?"
          )
        ) {
          submitting = true;
        } else {
          event.preventDefault();
          event.stopImmediatePropagation();
        }
      },
      true
    );
    // Leaving by a link or closing the tab would also lose them.
    window.addEventListener("beforeunload", function (event) {
      if (!submitting && dirtyCount > 0) {
        event.preventDefault();
        event.returnValue = "";
      }
    });
    window.addEventListener("pageshow", function () {
      submitting = false;
    });
    update();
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
    setupSaveBar();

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
