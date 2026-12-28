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

    // Identity batch rows can shift their i<n>- index after reload when an
    // earlier intra_dismiss row disappears from the queue; match failed rows
    // by their stable hidden player/target IDs instead of index name.
    if (action === "/actions/identity/save-all") {
      const idForm = document.getElementById("identity-save-all");
      if (!idForm) {
        return;
      }
      const sentGroups = {};
      Object.keys(sent).forEach(function (name) {
        const m = /^(i\d+)-(.+)$/.exec(name);
        if (!m) {
          return;
        }
        (sentGroups[m[1]] = sentGroups[m[1]] || {})[m[2]] = sent[name][0];
      });
      const candidateBlocks = [];
      document.querySelectorAll("tbody.cand").forEach(function (tbody) {
        const fields = Array.prototype.filter.call(
          tbody.querySelectorAll('[form="identity-save-all"]'),
          function (el) {
            return Boolean(el.name);
          }
        );
        if (fields.length === 0) {
          return;
        }
        const hidden = {};
        fields.forEach(function (el) {
          if (el.type === "hidden") {
            const m = /^i\d+-(.+)$/.exec(el.name);
            if (m) {
              hidden[m[1]] = el.value;
            }
          }
        });
        candidateBlocks.push({ tbody: tbody, fields: fields, hidden: hidden });
      });

      const keyFields = [
        "source_system",
        "source_player_id",
        "target_ittf_id",
        "target_source_system",
        "target_source_player_id",
        "suggested_action",
      ];
      function matchCandidate(group, block) {
        const exact = keyFields.every(function (k) {
          return (group[k] || "") === (block.hidden[k] || "");
        });
        if (exact) {
          return { matched: true, swapped: false };
        }
        if (
          group.source_system &&
          group.source_system === group.target_source_system &&
          group.source_system === block.hidden.source_system &&
          group.source_system === block.hidden.target_source_system &&
          group.source_player_id &&
          group.target_source_player_id &&
          group.source_player_id === block.hidden.target_source_player_id &&
          group.target_source_player_id === block.hidden.source_player_id
        ) {
          return { matched: true, swapped: true };
        }
        return { matched: false, swapped: false };
      }

      const restoredId = [];
      Object.keys(sentGroups).forEach(function (prefix) {
        const group = sentGroups[prefix];
        const hits = candidateBlocks
          .map(function (b) {
            return { block: b, res: matchCandidate(group, b) };
          })
          .filter(function (x) {
            return x.res.matched;
          });
        if (hits.length !== 1) {
          return;
        }
        const hit = hits[0];
        let actionVal = group.action_type;
        if (hit.res.swapped) {
          if (actionVal === "intra_merge") {
            actionVal = "intra_merge_reverse";
          } else if (actionVal === "intra_merge_reverse") {
            actionVal = "intra_merge";
          }
        }
        hit.block.fields.forEach(function (el) {
          const m = /^i\d+-(.+)$/.exec(el.name);
          if (!m || el.type === "hidden") {
            return;
          }
          if (m[1] === "action_type" && actionVal !== undefined) {
            el.checked = el.value === actionVal;
            if (el.checked) {
              restoredId.push(el);
            }
          } else if (m[1] === "note" && group.note !== undefined) {
            el.value = group.note;
            restoredId.push(el);
          }
        });
      });

      if (restoredId.length > 0) {
        idForm.classList.add("has-error");
        restoredId[0].scrollIntoView({ block: "center" });
        restoredId[0].focus({ preventScroll: true });
      }
      return;
    }

    // Score batch rows can also shift their s<n>- index after reload when an
    // earlier dismissed row disappears from the live dbt check; match failed
    // rows by their stable hidden (source_system, check_name, match_key,
    // item_key) tuple instead of index name.
    if (action === "/actions/score/save-all") {
      const scoreForm = document.getElementById("scores-save-all");
      if (!scoreForm) {
        return;
      }
      const sentScoreGroups = {};
      Object.keys(sent).forEach(function (name) {
        const m = /^(s\d+)-(.+)$/.exec(name);
        if (!m) {
          return;
        }
        (sentScoreGroups[m[1]] = sentScoreGroups[m[1]] || {})[m[2]] =
          sent[name][0];
      });
      const scoreRows = [];
      document.querySelectorAll("tr").forEach(function (tr) {
        const fields = Array.prototype.filter.call(
          tr.querySelectorAll('[form="scores-save-all"]'),
          function (el) {
            return Boolean(el.name);
          }
        );
        if (fields.length === 0) {
          return;
        }
        const hidden = {};
        fields.forEach(function (el) {
          if (el.type === "hidden") {
            const m = /^s\d+-(.+)$/.exec(el.name);
            if (m) {
              hidden[m[1]] = el.value;
            }
          }
        });
        scoreRows.push({ tr: tr, fields: fields, hidden: hidden });
      });

      const scoreKeyFields = [
        "source_system",
        "check_name",
        "match_key",
        "item_key",
      ];
      const restoredScore = [];
      Object.keys(sentScoreGroups).forEach(function (prefix) {
        const group = sentScoreGroups[prefix];
        const hits = scoreRows.filter(function (row) {
          return scoreKeyFields.every(function (k) {
            return (group[k] || "") === (row.hidden[k] || "");
          });
        });
        if (hits.length !== 1) {
          return;
        }
        hits[0].fields.forEach(function (el) {
          const m = /^s\d+-(.+)$/.exec(el.name);
          if (!m || el.type === "hidden") {
            return;
          }
          if (m[1] === "action_type" && group.action_type !== undefined) {
            el.checked = el.value === group.action_type;
            if (el.checked) {
              restoredScore.push(el);
            }
          } else if (m[1] === "note" && group.note !== undefined) {
            el.value = group.note;
            restoredScore.push(el);
          }
        });
      });

      if (restoredScore.length > 0) {
        scoreForm.classList.add("has-error");
        restoredScore[0].scrollIntoView({ block: "center" });
        restoredScore[0].focus({ preventScroll: true });
      }
      return;
    }

    // WTT duplicate batch rows can shift their w<n>- index after reload when an
    // earlier saved pair disappears; match failed rows by stable (id_a, id_b).
    if (action === "/actions/wtt-alias/save-all") {
      const aliasForm = document.getElementById("wtt-alias-save-all");
      if (!aliasForm) {
        return;
      }
      const sentAliasGroups = {};
      Object.keys(sent).forEach(function (name) {
        const m = /^(w\d+)-(.+)$/.exec(name);
        if (!m) {
          return;
        }
        (sentAliasGroups[m[1]] = sentAliasGroups[m[1]] || {})[m[2]] =
          sent[name][0];
      });
      const aliasRows = [];
      document.querySelectorAll("tr").forEach(function (tr) {
        const fields = Array.prototype.filter.call(
          tr.querySelectorAll('[form="wtt-alias-save-all"]'),
          function (el) {
            return Boolean(el.name);
          }
        );
        if (fields.length === 0) {
          return;
        }
        const hidden = {};
        fields.forEach(function (el) {
          if (el.type === "hidden") {
            const m = /^w\d+-(.+)$/.exec(el.name);
            if (m) {
              hidden[m[1]] = el.value;
            }
          }
        });
        aliasRows.push({ tr: tr, fields: fields, hidden: hidden });
      });

      const restoredAlias = [];
      Object.keys(sentAliasGroups).forEach(function (prefix) {
        const group = sentAliasGroups[prefix];
        const hits = aliasRows.filter(function (row) {
          return (
            (group.id_a || "") === (row.hidden.id_a || "") &&
            (group.id_b || "") === (row.hidden.id_b || "")
          );
        });
        if (hits.length !== 1) {
          return;
        }
        hits[0].fields.forEach(function (el) {
          const m = /^w\d+-(.+)$/.exec(el.name);
          if (!m || el.type === "hidden") {
            return;
          }
          if (m[1] === "action_type" && group.action_type !== undefined) {
            el.checked = el.value === group.action_type;
            if (el.checked) {
              restoredAlias.push(el);
            }
          } else if (m[1] === "note" && group.note !== undefined) {
            el.value = group.note;
            restoredAlias.push(el);
          }
        });
      });

      if (restoredAlias.length > 0) {
        aliasForm.classList.add("has-error");
        restoredAlias[0].scrollIntoView({ block: "center" });
        restoredAlias[0].focus({ preventScroll: true });
      }
      return;
    }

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
        if (vals.length > 0) {
          el.checked = vals.indexOf(el.value) !== -1;
          if (el.checked) {
            restored.push(el);
          }
        }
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

  // Save all bars (Player links + Scores + Player details): count rows whose
  // fields differ from what the page loaded with. Grey = nothing to save,
  // amber = queued/unsaved, green = saved, red = the last save failed.
  function setupSaveBar() {
    const bars = Array.prototype.slice.call(
      document.querySelectorAll("[data-save-bar]")
    );
    if (bars.length === 0) {
      return;
    }

    const states = [];
    let submitting = false;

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

    function isFieldDirty(el) {
      if (!el.name || el.type === "hidden" || el.tagName === "BUTTON") {
        return false;
      }
      if (el.type === "radio" || el.type === "checkbox") {
        return el.checked !== el.defaultChecked;
      }
      return el.value !== loadedValue(el);
    }

    function totalDirty() {
      return states.reduce(function (sum, s) {
        return sum + s.dirtyCount;
      }, 0);
    }

    bars.forEach(function (bar) {
      const form = bar.querySelector("form");
      const status = bar.querySelector("[data-save-status]");
      const btn = bar.querySelector('button[type="submit"]');
      const resetBtn = bar.querySelector("[data-save-reset]");
      if (!form || !status || !btn) {
        return;
      }
      let startText = (status.textContent || "").trim();
      const idleText = (
        bar.getAttribute("data-save-idle") || startText
      ).trim();
      const baseLabel =
        (bar.getAttribute("data-save-label") || "Save all changes").trim();
      const nounParts = (
        bar.getAttribute("data-save-noun") || "player|players"
      ).split("|");
      const singular = nounParts[0] || "player";
      const plural = nounParts[1] || singular + "s";

      const state = {
        bar: bar,
        form: form,
        showError: bar.classList.contains("is-error"),
        dirtyCount: 0,
      };
      states.push(state);

      function update() {
        const rows = new Set();
        const formRows = new Set();
        Array.prototype.forEach.call(form.elements, function (el) {
          // A compare table groups one candidate's lines in a tbody.
          const tr = el.closest("tbody.cand") || el.closest("tr");
          if (tr) {
            formRows.add(tr);
          }
          if (isFieldDirty(el)) {
            rows.add(tr || el);
          }
        });
        formRows.forEach(function (tr) {
          if (rows.has(tr)) {
            tr.classList.add("row-dirty");
          } else {
            tr.classList.remove("row-dirty");
          }
        });
        state.dirtyCount = rows.size;
        const labelCount =
          state.dirtyCount + " " + (state.dirtyCount === 1 ? singular : plural);
        if (resetBtn) {
          resetBtn.hidden = state.dirtyCount === 0;
        }

        if (state.showError) {
          btn.disabled = false;
          btn.textContent = baseLabel;
          return;
        }
        if (state.dirtyCount > 0) {
          bar.classList.remove("is-saved", "is-error");
          bar.classList.add("is-dirty");
          status.textContent = labelCount + " queued, not saved yet.";
          btn.disabled = false;
          btn.textContent = baseLabel + " (" + state.dirtyCount + ")";
        } else {
          bar.classList.remove("is-dirty");
          status.textContent = startText;
          btn.disabled = true;
          btn.textContent = baseLabel;
        }
      }

      state.update = update;

      if (resetBtn) {
        resetBtn.addEventListener("click", function () {
          form.reset();
          form.classList.remove("has-error");
          state.showError = false;
          startText = idleText;
          bar.classList.remove("is-error", "is-saved");
          update();
        });
      }
      update();
    });

    function onEdit(event) {
      const el = event.target;
      if (!el || !el.form) {
        return;
      }
      states.forEach(function (s) {
        if (s.form === el.form) {
          s.showError = false;
          s.bar.classList.remove("is-error");
          s.form.classList.remove("has-error");
          s.update();
        }
      });
    }
    document.addEventListener("input", onEdit);
    document.addEventListener("change", onEdit);

    document.addEventListener(
      "submit",
      function (event) {
        const own = states.some(function (s) {
          return s.form === event.target;
        });
        const otherDirty = states.reduce(function (sum, s) {
          return s.form === event.target ? sum : sum + s.dirtyCount;
        }, 0);
        if (own && otherDirty === 0) {
          submitting = true;
          return;
        }
        const unsaved = own ? otherDirty : totalDirty();
        if (unsaved === 0) {
          return;
        }
        const items = unsaved + (unsaved === 1 ? " item" : " items");
        if (
          window.confirm(
            "Queued changes for " +
              items +
              " are not saved yet and will be lost. Continue?"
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
    window.addEventListener("beforeunload", function (event) {
      if (!submitting && totalDirty() > 0) {
        event.preventDefault();
        event.returnValue = "";
      }
    });
    window.addEventListener("pageshow", function () {
      submitting = false;
    });
  }

  // At phone size each table row is shown as a card (style.css). Copy each
  // column name onto its cells so every value keeps its label there.
  // Compare tables stay tables (side scroll) so league and WTT lines line up.
  function labelTableCells() {
    document.querySelectorAll("table.data-table").forEach(function (table) {
      if (table.classList.contains("compare-table")) {
        return;
      }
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
