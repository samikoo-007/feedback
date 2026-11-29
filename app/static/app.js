(function () {
  const params = new URLSearchParams(location.search);
  let meta = null;
  let selectedNps = null;
  let selectedStrengths = [];

  function $(id) {
    return document.getElementById(id);
  }

  const LANG_LABELS = { fi: "FI", se: "SV", en: "EN" };
  const HTML_LANG = { fi: "fi", se: "sv", en: "en" };

  function applyI18n() {
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      el.textContent = t(el.getAttribute("data-i18n"));
    });
    document.querySelectorAll("[data-i18n-aria]").forEach((el) => {
      el.setAttribute("aria-label", t(el.getAttribute("data-i18n-aria")));
    });
    document.documentElement.lang = HTML_LANG[getLang()] || "fi";
    renderLangSwitch();
    updateStrengthCount();
  }

  function renderLangSwitch() {
    const box = $("lang-switch");
    box.innerHTML = "";
    ["fi", "se", "en"].forEach((lang) => {
      const b = document.createElement("button");
      b.type = "button";
      b.setAttribute("aria-pressed", getLang() === lang ? "true" : "false");
      b.textContent = LANG_LABELS[lang];
      b.addEventListener("click", () => {
        setLang(lang);
        applyI18n();
      });
      box.appendChild(b);
    });
  }

  function show(view) {
    ["gate", "form", "thanks", "already", "expired"].forEach((name) => {
      $("view-" + name).classList.toggle("hidden", name !== view);
    });
  }

  function showError(el, msg) {
    el.querySelector("p").textContent = msg || t("error");
    el.classList.remove("hidden");
  }

  function updateStrengthCount() {
    const el = $("strength-count");
    if (el) el.textContent = t("strengthsHint").replace("{n}", String(selectedStrengths.length));
  }

  function gateErrorText(err) {
    return err && err.status === 429 ? t("locked") : t("errGate");
  }

  function normalizePin(raw) {
    return String(raw || "")
      .replace(/\D/g, "")
      .slice(0, 4);
  }

  async function api(path, options) {
    const res = await fetch(path, {
      credentials: "same-origin",
      ...options,
      headers: {
        ...(options && options.headers ? options.headers : {}),
      },
    });
    let data = null;
    try {
      data = await res.json();
    } catch (_) {
      data = null;
    }
    if (!res.ok) {
      const detail = (data && (data.code || data.detail)) || t("error");
      const err = new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
      err.status = res.status;
      err.code = (data && data.code) || (typeof detail === "string" ? detail : "");
      err.payload = data;
      throw err;
    }
    return data;
  }

  function handleAccessError(err) {
    const raw = String(
      (err && err.code) ||
        (err && err.message) ||
        (err && err.payload && (err.payload.code || err.payload.detail)) ||
        ""
    );
    if (
      (err && err.status === 410) ||
      raw === "already_used" ||
      raw.indexOf("already_used") !== -1
    ) {
      show("already");
      applyI18n();
      return true;
    }
    if (raw === "expired" || raw.indexOf("expired") !== -1) {
      show("expired");
      applyI18n();
      return true;
    }
    return false;
  }

  function fillSelects() {
    const role = $("role");
    role.innerHTML = "";
    meta.roles.forEach((r) => {
      const o = document.createElement("option");
      o.value = r;
      o.textContent = r;
      role.appendChild(o);
    });

    const nps = $("nps");
    nps.innerHTML = "";
    for (let i = 0; i <= 10; i++) {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = String(i);
      b.setAttribute("aria-pressed", "false");
      b.addEventListener("click", () => {
        selectedNps = i;
        [...nps.children].forEach((c) => c.setAttribute("aria-pressed", c === b ? "true" : "false"));
        $("form-error").classList.add("hidden");
      });
      nps.appendChild(b);
    }

    const strengths = $("strengths");
    strengths.innerHTML = "";
    selectedStrengths = [];
    meta.strengths.forEach((s) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "fb-vahvuus";
      chip.textContent = s;
      chip.setAttribute("aria-pressed", "false");
      chip.addEventListener("click", () => {
        const idx = selectedStrengths.indexOf(s);
        if (idx >= 0) {
          selectedStrengths.splice(idx, 1);
        } else if (selectedStrengths.length < 3) {
          selectedStrengths.push(s);
        }
        [...strengths.children].forEach((c) => {
          const active = selectedStrengths.includes(c.textContent);
          c.setAttribute("aria-pressed", active ? "true" : "false");
          c.disabled = !active && selectedStrengths.length >= 3;
        });
        updateStrengthCount();
      });
      strengths.appendChild(chip);
    });
    updateStrengthCount();
  }

  async function unlock(token, pin) {
    const q = new URLSearchParams({ token, pin: normalizePin(pin) });
    const res = await api("/api/verify-access?" + q.toString());
    const target = res && res.target;
    $("invite-target").textContent = target || "";
    $("invite-info").classList.toggle("hidden", !target);
    show("form");
  }

  function renderStrengthBars(container, strengthCounts) {
    container.innerHTML = "";
    const entries = Object.entries(strengthCounts || {}).sort((a, b) => b[1] - a[1]);
    if (!entries.length) return;
    const max = entries[0][1] || 1;
    entries.forEach(([label, count], index) => {
      const row = document.createElement("div");
      row.className = "fb-palkki" + (index === 0 ? " karki" : "");
      const head = document.createElement("div");
      head.className = "rivi";
      const name = document.createElement("span");
      name.className = "nimi";
      name.textContent = label;
      const num = document.createElement("span");
      num.className = "maara";
      num.textContent = String(count);
      head.appendChild(name);
      head.appendChild(num);
      const track = document.createElement("div");
      track.className = "ura";
      const bar = document.createElement("div");
      bar.className = "tayte";
      bar.style.width = Math.max(4, (count / max) * 100) + "%";
      track.appendChild(bar);
      row.appendChild(head);
      row.appendChild(track);
      container.appendChild(row);
    });
  }

  async function loadPublicStats() {
    try {
      const data = await api("/api/public-stats");
      $("public-stats").classList.remove("hidden");
      const npsVal = data.nps != null ? data.nps : data.nps_avg;
      $("stat-nps").textContent = npsVal == null ? "–" : String(npsVal);
      $("stat-count").textContent = String(data.count);
      renderStrengthBars($("stat-strengths"), data.strength_counts || {});
    } catch (_) {
      $("public-stats").classList.add("hidden");
    }
  }

  async function init() {
    applyI18n();
    meta = await api("/api/meta");
    fillSelects();

    const token = (params.get("token") || "").trim();
    const pin = normalizePin(params.get("pin") || "");
    $("token-input").value = token;
    $("pin-input").value = pin;

    if (token) {
      try {
        await unlock(token, pin);
      } catch (err) {
        if (handleAccessError(err)) return;
        show("gate");
        if (pin) {
          showError($("gate-error"), gateErrorText(err));
        }
      }
    } else {
      show("gate");
    }

    $("gate-form").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      $("gate-error").classList.add("hidden");
      if (normalizePin($("pin-input").value).length !== 4) {
        showError($("gate-error"), t("errPinMissing"));
        $("pin-input").focus();
        return;
      }
      try {
        await unlock($("token-input").value.trim(), $("pin-input").value);
      } catch (err) {
        if (handleAccessError(err)) return;
        showError($("gate-error"), gateErrorText(err));
      }
    });

    $("pin-input").addEventListener("input", () => {
      $("pin-input").value = normalizePin($("pin-input").value);
    });

    const SUBMIT_COOLDOWN_MS = 60_000;
    let submitBusy = false;
    let submitNextAllowedAt = 0;

    $("feedback-form").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const btn = $("submit-btn");
      const now = Date.now();
      if (submitBusy || now < submitNextAllowedAt) return;

      $("form-error").classList.add("hidden");
      if (selectedNps === null) {
        showError($("form-error"), t("errNps"));
        $("nps").querySelector("button").focus();
        return;
      }

      submitBusy = true;
      submitNextAllowedAt = now + SUBMIT_COOLDOWN_MS;
      btn.disabled = true;
      btn.textContent = t("loading");

      try {
        await api("/api/submit", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            role: $("role").value,
            nps: selectedNps,
            strengths: selectedStrengths,
            comment: $("comment").value,
          }),
        });
        show("thanks");
        window.scrollTo(0, 0);
        await loadPublicStats();
      } catch (err) {
        showError($("form-error"), err.status === 429 ? t("locked") : t("errSubmit"));
        const remain = Math.max(0, submitNextAllowedAt - Date.now());
        window.setTimeout(() => {
          btn.disabled = false;
          btn.textContent = t("submit");
        }, remain);
      } finally {
        submitBusy = false;
      }
    });
  }

  init().catch((err) => {
    if (handleAccessError(err)) return;
    show("gate");
    showError($("gate-error"), err.message || t("error"));
  });
})();
