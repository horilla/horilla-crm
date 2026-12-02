/**
 * Import wizard behaviour (upload step, field mapping, import action, result page).
 *
 * The wizard's steps are swapped into #import-container by HTMX, so nothing here runs once at
 * page load: init() looks for each step's root element and sets it up, and it runs again after
 * every swap. Every setup is guarded per element, so running it twice does no harm.
 * Text and URLs that need translating or reversing come from data-* attributes in the templates.
 */
(function () {
    "use strict";

    // Loaded again by HTMX with each step: just run the setup again.
    if (window.HorillaImportWizard) {
        window.HorillaImportWizard.init();
        return;
    }

    var wizard = { discard: null, wasOpen: false };
    var discardTimer = null;

    /* ---------- shared helpers ---------- */

    // Height of the tab pane that clips the wizard, measured down from `el`.
    function roomBelow(el) {
        var host = el.closest("#import-data-view-content") || document.documentElement;
        var hostStyle = getComputedStyle(host);
        var bottom = host.getBoundingClientRect().bottom - parseFloat(hostStyle.paddingBottom || 0);
        return bottom - el.getBoundingClientRect().top;
    }

    function pill(classes, text) {
        var span = document.createElement("span");
        span.className = classes;
        span.style.whiteSpace = "nowrap";
        span.style.display = "inline-block";
        span.textContent = text;
        return span;
    }

    /* ---------- step 1: upload ---------- */

    function initUpload() {
        var config = document.getElementById("import-config");
        if (config) {
            wizard.upload = {
                label: config.dataset.uploadLabel || "",
                hint: config.dataset.uploadHint || "",
            };
            wizard.discard = { url: config.dataset.discardUrl, token: config.dataset.csrf };
        }
    }

    function onUploadChange(event) {
        var input = event.target;
        if (!input || input.id !== "profileImageUpload") return;
        var box = document.getElementById("uploadBoxContent");
        if (!box) return;
        var file = input.files[0];
        var clearBtn = document.getElementById("clearImportFile");
        if (clearBtn) clearBtn.style.display = file ? "" : "none";
        box.replaceChildren();
        if (file) {
            var name = document.createElement("p");
            name.className = "text-sm font-semibold text-gray-700 truncate max-w-full";
            name.textContent = file.name;
            box.appendChild(name);
            return;
        }
        var upload = wizard.upload || { label: "", hint: "" };
        var icon = document.createElement("i");
        icon.className = "fa-solid fa-arrow-up-from-bracket text-xl mb-2 text-gray-500";
        var title = document.createElement("p");
        title.className = "text-sm font-semibold text-gray-700";
        title.textContent = upload.label;
        var hint = document.createElement("p");
        hint.className = "text-xs text-[#9e9e9e]";
        hint.textContent = upload.hint;
        box.append(icon, title, hint);
    }

    function onClearClick(event) {
        var btn = event.target.closest("#clearImportFile");
        if (!btn) return;
        event.preventDefault();
        event.stopPropagation();
        var input = document.getElementById("profileImageUpload");
        if (!input) return;
        // A file already saved on the server is deleted too, so "Clear" really starts over.
        if (btn.dataset.discardUrl) {
            fetch(btn.dataset.discardUrl, { method: "POST", headers: { "X-CSRFToken": btn.dataset.csrf } })
                .catch(function () {});
            delete btn.dataset.discardUrl;
        }
        input.value = "";
        input.required = true;
        input.dispatchEvent(new Event("change", { bubbles: true }));
    }

    /* ---------- leaving the wizard discards the unfinished import ---------- */

    function sendDiscard() {
        var cfg = wizard.discard;
        if (!cfg || !cfg.url || !navigator.sendBeacon) return;
        var data = new FormData();
        data.append("csrfmiddlewaretoken", cfg.token);
        navigator.sendBeacon(cfg.url, data);
    }

    function bindGuard() {
        // Real page unload: tab closed, page reloaded, or a normal link followed.
        window.addEventListener("pagehide", function () {
            if (document.getElementById("import-container")) sendDiscard();
        });
        // In-app navigation never unloads the page: the wizard just disappears from it. Wait a
        // moment so a step swap that re-renders the wizard is not mistaken for leaving.
        new MutationObserver(function () {
            clearTimeout(discardTimer);
            discardTimer = setTimeout(function () {
                if (document.getElementById("import-container")) {
                    wizard.wasOpen = true;
                } else if (wizard.wasOpen) {
                    wizard.wasOpen = false;
                    sendDiscard();
                }
            }, 400);
        }).observe(document.body, { childList: true, subtree: true });
        wizard.wasOpen = !!document.getElementById("import-container");
    }

    /* ---------- step 2: field mapping ---------- */

    function initMapping() {
        var root = document.getElementById("import-map-layout");
        if (!root || root.dataset.wizardReady) return;
        root.dataset.wizardReady = "1";

        var label = root.dataset;
        var rows = Array.prototype.slice.call(root.querySelectorAll(".import-field-row"));
        var PILL = "text-xs font-medium me-2 px-2.5 py-0.5 rounded-full inline-block whitespace-nowrap";
        var SOFT = "bg-primary-100 border border-primary-600 text-primary-600 " + PILL;
        var states = {
            check: ["map-badge-check bg-primary-600 text-white " + PILL, label.labelCheck],
            not: ["map-badge-open bg-primary-600 text-white " + PILL, label.labelNot],
            done: [SOFT, label.labelDone],
            fb: ["map-badge-fb " + SOFT, label.labelFallback],
            mix: ["map-badge-mix " + SOFT, label.labelMixed],
        };
        var VALUE_PILL = "text-xs font-medium px-2 py-0.5 rounded-full inline-block whitespace-nowrap";
        var valueStates = {
            fb: ["map-badge-fbv bg-primary-100 border border-primary-600 text-primary-600 " + VALUE_PILL, label.labelFallback],
            not: ["map-badge-open bg-primary-600 text-white " + VALUE_PILL, label.labelNot],
        };

        // The panes stay hidden until their size is set (no jump on first paint); this makes
        // sure they always appear, even if something below fails.
        setTimeout(function () { root.style.visibility = ""; }, 600);

        function close() {
            root.classList.remove("has-detail");
            root.querySelectorAll(".import-detail").forEach(function (d) { d.style.display = "none"; });
            rows.forEach(function (r) { r.classList.remove("is-active"); });
            root.dataset.open = "";
        }

        function show(name) {
            root.classList.add("has-detail");
            root.dataset.open = name;
            root.querySelectorAll(".import-detail").forEach(function (d) {
                d.style.display = d.dataset.detail === name ? "" : "none";
            });
            rows.forEach(function (r) { r.classList.toggle("is-active", r.dataset.field === name); });
        }

        // Every field keeps its inputs in the form (one submit still posts them all); the panes
        // only choose which field's card is visible. Clicking the open field again keeps it
        // open; only the x closes it.
        root.addEventListener("click", function (e) {
            if (e.target.closest(".import-close")) { close(); return; }
            var row = e.target.closest(".import-field-row");
            if (row) show(row.dataset.field);
        });

        // The table starts full width. A field with a validation error is opened by the server;
        // this covers a page built without that.
        var err = root.querySelector(".import-detail .text-red-500.text-xs");
        if (err && !root.dataset.open) show(err.closest(".import-detail").dataset.detail);

        function setPill(cell, state, table) {
            var spec = table[state];
            cell.replaceChildren(pill(spec[0], spec[1]));
        }

        // In the "Match values" table, a value with no match uses the fallback when one is set.
        function refreshValueRows(values, hasFallback) {
            if (!values) return;
            values.querySelectorAll('[id^="status-"]').forEach(function (cell) {
                if (hasFallback && cell.querySelector(".map-badge-open")) setPill(cell, "fb", valueStates);
                else if (!hasFallback && cell.querySelector(".map-badge-fbv")) setPill(cell, "not", valueStates);
            });
        }

        // Keep the list honest: which file column feeds each field, and whether its values are
        // matched, covered by a fallback, or still need a look.
        function refreshList() {
            rows.forEach(function (row) {
                var name = row.dataset.field;
                var select = root.querySelector('select[name="file_header_' + name + '"]');
                var column = select ? select.value : "";
                var fb = root.querySelector('[name="replace_' + name + '"]');
                var hasFallback = !!(fb && fb.value && fb.value.trim());
                var sub = root.querySelector('[data-map-col="' + name + '"]');
                if (sub) sub.textContent = column || "—";
                var badge = document.getElementById("status-" + name);
                var values = document.getElementById("value-mapping-" + name);
                if (!badge) return;

                // A fallback fills the field for empty cells and, on choice/lookup fields, for
                // file values with no match; with no column at all it fills every row.
                var want;
                if (!column) {
                    want = hasFallback ? "fb" : "not";
                } else if (values && values.querySelector(".map-badge-open, .map-badge-fbv")) {
                    var total = values.querySelectorAll('[id^="status-"]').length;
                    var unmatched = values.querySelectorAll(".map-badge-open, .map-badge-fbv").length;
                    // All values on the fallback is "Using Fallback"; a mix is "Mapped + Fallback".
                    want = !hasFallback ? "check" : (unmatched >= total ? "fb" : "mix");
                } else {
                    want = "done";
                }
                if (values) values.style.display = column ? "" : "none";
                refreshValueRows(values, hasFallback);

                var cur = badge.querySelector(".map-badge-check") ? "check"
                    : badge.querySelector(".map-badge-mix") ? "mix"
                    : badge.querySelector(".map-badge-fb") ? "fb"
                    : badge.querySelector(".map-badge-open") ? "not" : "done";
                if (cur !== want) setPill(badge, want, states);
            });
        }

        function later() { setTimeout(refreshList, 50); }
        root.addEventListener("change", later);
        root.addEventListener("input", later);
        // Select2 dropdowns raise a jQuery change event that plain listeners never see.
        if (window.jQuery) window.jQuery(root).on("change", "select", later);

        // Fill the room left in the tab pane, down to the Previous/Next buttons, as a maximum
        // (a short list stays short). Everything after the panes must stay visible, so count its
        // height and margins, plus the gap under the panes themselves.
        function fit() {
            if (window.innerWidth < 768) { root.style.maxHeight = ""; root.style.visibility = ""; return; }
            var reserve = parseFloat(getComputedStyle(root).marginBottom || 0);
            for (var el = root.nextElementSibling; el; el = el.nextElementSibling) {
                if (el.tagName === "SCRIPT" || el.tagName === "STYLE") continue;
                var st = getComputedStyle(el);
                if (st.display === "none") continue;
                reserve += el.getBoundingClientRect().height + parseFloat(st.marginTop || 0) + parseFloat(st.marginBottom || 0);
            }
            root.style.maxHeight = Math.max(240, roomBelow(root) - reserve - 8) + "px";
            root.style.visibility = "";
        }

        // Handlers on the document or window must not outlive this step's page.
        function onSwap() {
            if (!document.body.contains(root)) {
                document.removeEventListener("htmx:afterSwap", onSwap);
                window.removeEventListener("resize", fit);
                return;
            }
            setTimeout(refreshList, 0);
        }
        document.addEventListener("htmx:afterSwap", onSwap);
        window.addEventListener("resize", fit);

        refreshList();
        fit();
        requestAnimationFrame(fit);
        setTimeout(fit, 150);
    }

    /* ---------- step 3: import action ---------- */

    function initAction() {
        var box = document.getElementById("import-match-box");
        var radios = document.querySelectorAll('#step3 input[name="import_option"]');
        if (!box || !radios.length || box.dataset.wizardReady) return;
        box.dataset.wizardReady = "1";
        // Matching fields only matter when existing records can be updated.
        function sync() {
            var picked = document.querySelector('#step3 input[name="import_option"]:checked');
            box.style.display = picked && picked.value === "1" ? "none" : "";
        }
        radios.forEach(function (r) { r.addEventListener("change", sync); });
        sync();
    }

    /* ---------- result page ---------- */

    function initResult() {
        var box = document.getElementById("import-success");
        if (!box || !box.hasAttribute("data-fit") || box.dataset.wizardReady) return;
        box.dataset.wizardReady = "1";
        // Make the page as tall as the pane that clips it, so the card fills it.
        function fit() {
            if (!document.body.contains(box)) { window.removeEventListener("resize", fit); return; }
            box.style.height = Math.max(240, roomBelow(box)) + "px";
        }
        fit();
        requestAnimationFrame(fit);
        setTimeout(fit, 150);
        window.addEventListener("resize", fit);
    }

    /* ---------- start ---------- */

    wizard.init = function () {
        initUpload();
        initMapping();
        initAction();
        initResult();
    };

    document.addEventListener("change", onUploadChange);
    document.addEventListener("click", onClearClick);
    bindGuard();
    // Each HTMX swap brings a new step (or a new copy of this page): set it up.
    document.addEventListener("htmx:afterSettle", function () { wizard.init(); });

    window.HorillaImportWizard = wizard;
    wizard.init();
})();
