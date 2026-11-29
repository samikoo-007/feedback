(function () {
  const TEMPLATE_KEYS = [
    "invite_subject_fi", "invite_body_fi",
    "invite_subject_se", "invite_body_se",
    "invite_subject_en", "invite_body_en",
    "reminder1_subject_fi", "reminder1_body_fi",
    "reminder1_subject_se", "reminder1_body_se",
    "reminder1_subject_en", "reminder1_body_en",
    "reminder2_subject_fi", "reminder2_body_fi",
    "reminder2_subject_se", "reminder2_body_se",
    "reminder2_subject_en", "reminder2_body_en",
  ];

  let lastStats = null;
  let lastOpenComments = [];
  let commentsExpanded = false;
  const COMMENTS_PREVIEW = 8;

  function $(id) {
    return document.getElementById(id);
  }

  function formatCommentsForAi(items) {
    if (!items.length) return "";
    const lines = [
      "# Avoimet palautteet",
      "# Kentät: päivämäärä | rooli | NPS | kohde | palaute",
      "",
    ];
    items.forEach((r, i) => {
      const date = (r.created_at || "").slice(0, 10);
      lines.push(`${i + 1}. [${date}] NPS ${r.nps} | ${r.role} | ${r.target}`);
      lines.push(r.comment.trim());
      lines.push("");
    });
    return lines.join("\n").trim() + "\n";
  }

  function formatPublishSummary(stats) {
    if (!stats) return "";
    const lines = [
      "# Palaute — julkaistava yhteenveto",
      "",
      `NPS: ${stats.nps == null ? "—" : stats.nps}`,
      `Vastauksia: ${stats.count || 0}`,
      `Lähetettyjä kutsuja: ${stats.invitation_count != null ? stats.invitation_count : (stats.invitations || []).length}`,
      "",
    ];
    if (stats.nps != null) {
      lines.push(
        `Suosittelijat: ${stats.promoters_pct}% · Passiiviset: ${stats.passives_pct}% · Arvostelijat: ${stats.detractors_pct}%`
      );
      lines.push("");
    }
    lines.push("## Roolien %-jakauma");
    (stats.role_distribution || []).forEach((row) => {
      lines.push(`- ${row.label}: ${row.pct}% (${row.count})`);
    });
    lines.push("");
    lines.push("## Kohteiden %-jakauma");
    (stats.target_distribution || []).forEach((row) => {
      lines.push(`- ${row.label}: ${row.pct}% (${row.count})`);
    });
    lines.push("");
    lines.push("## Laatusanat");
    const strengths = Object.entries(stats.strength_counts || {}).sort((a, b) => b[1] - a[1]);
    strengths.forEach(([label, count]) => {
      lines.push(`- ${label}: ${count}`);
    });
    lines.push("");
    lines.push("## Avoimet palautteet");
    const comments = (stats.responses || []).filter((r) => (r.comment || "").trim());
    if (!comments.length) {
      lines.push("(ei avoimia kommentteja)");
    } else {
      comments.forEach((r, i) => {
        lines.push(`${i + 1}. [${(r.created_at || "").slice(0, 10)}] ${r.role} · NPS ${r.nps}`);
        lines.push(r.comment.trim());
        lines.push("");
      });
    }
    return lines.join("\n").trim() + "\n";
  }

  function renderPctBars(container, rows) {
    container.innerHTML = "";
    if (!rows || !rows.length) {
      const empty = document.createElement("p");
      empty.className = "ps-pieni";
      empty.textContent = "–";
      container.appendChild(empty);
      return;
    }
    const max = rows[0].pct || 1;
    rows.forEach((row) => {
      const el = document.createElement("div");
      el.className = "fb-palkki";
      el.innerHTML =
        '<div class="rivi"><span class="nimi"></span><span class="maara"></span></div>' +
        '<div class="ura"><div class="tayte"></div></div>';
      el.querySelectorAll("span")[0].textContent = row.label;
      el.querySelectorAll("span")[1].textContent = `${row.pct}% (${row.count})`;
      el.querySelector(".tayte").style.width = Math.max(8, (row.pct / max) * 100) + "%";
      container.appendChild(el);
    });
  }

  function renderOpenComments() {
    const list = $("responses-list");
    const empty = $("open-feedback-empty");
    const more = $("responses-more");
    const exportBox = $("comments-export");
    list.innerHTML = "";
    exportBox.value = formatCommentsForAi(lastOpenComments);
    exportBox.classList.toggle("hidden", lastOpenComments.length === 0);

    if (!lastOpenComments.length) {
      empty.classList.remove("hidden");
      more.classList.add("hidden");
      return;
    }
    empty.classList.add("hidden");

    const visible = commentsExpanded
      ? lastOpenComments
      : lastOpenComments.slice(0, COMMENTS_PREVIEW);

    visible.forEach((r) => {
      const row = document.createElement("div");
      row.className = "fb-vastaus";
      const meta = document.createElement("div");
      meta.className = "ps-seloste";
      meta.textContent = [(r.created_at || "").slice(0, 10), r.role, "NPS " + r.nps, r.target].join(" · ");
      const text = document.createElement("p");
      text.className = "teksti";
      text.textContent = r.comment.trim();
      row.appendChild(meta);
      row.appendChild(text);
      list.appendChild(row);
    });

    const hiddenCount = lastOpenComments.length - visible.length;
    if (hiddenCount > 0) {
      more.classList.remove("hidden");
      more.textContent = `+${hiddenCount} ${t("moreHidden")}`;
    } else {
      more.classList.add("hidden");
    }

    const toggle = $("toggle-comments-btn");
    toggle.textContent = commentsExpanded ? t("collapseList") : t("expandList");
    list.classList.toggle("rajattu", !commentsExpanded);
  }

  function applyI18n() {
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      el.textContent = t(el.getAttribute("data-i18n"));
    });
    const box = $("lang-switch");
    box.innerHTML = "";
    ["fi", "se", "en"].forEach((lang) => {
      const b = document.createElement("button");
      b.type = "button";
      b.setAttribute("aria-pressed", getLang() === lang ? "true" : "false");
      b.textContent = { fi: "FI", se: "SV", en: "EN" }[lang];
      b.addEventListener("click", () => {
        setLang(lang);
        applyI18n();
        if (lastStats) renderStats(lastStats);
      });
      box.appendChild(b);
    });
  }

  async function api(path, options) {
    const res = await fetch(path, {
      credentials: "same-origin",
      ...options,
    });
    let data = null;
    try {
      data = await res.json();
    } catch (_) {}
    if (!res.ok) {
      const detail = (data && data.detail) || t("error");
      const err = new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
      err.status = res.status;
      throw err;
    }
    return data;
  }

  function showLoggedIn(on) {
    $("view-login").classList.toggle("hidden", on);
    $("view-dash").classList.toggle("hidden", !on);
    $("logout-btn").classList.toggle("hidden", !on);
  }

  function renderStats(stats) {
    lastStats = stats;
    $("nps-score").textContent = stats.nps == null ? "—" : String(stats.nps);
    if (stats.nps != null) {
      $("nps-breakdown").textContent =
        `${t("promoters")}: ${stats.promoters_pct}% · ${t("passives")}: ${stats.passives_pct}% · ${t("detractors")}: ${stats.detractors_pct}%`;
    } else {
      $("nps-breakdown").textContent = "";
    }
    $("resp-count").textContent = String(stats.count || 0);
    $("inv-count").textContent = String(
      stats.invitation_count != null ? stats.invitation_count : (stats.invitations || []).length
    );

    renderPctBars($("role-bars"), stats.role_distribution || []);
    renderPctBars($("target-bars"), stats.target_distribution || []);

    const bars = $("strength-bars");
    bars.innerHTML = "";
    const entries = Object.entries(stats.strength_counts || {}).sort((a, b) => b[1] - a[1]);
    if (!entries.length) {
      const empty = document.createElement("p");
      empty.className = "ps-pieni";
      empty.textContent = "–";
      bars.appendChild(empty);
    } else {
      const max = entries[0][1] || 1;
      const totalResp = stats.count || 1;
      entries.forEach(([label, count]) => {
        const row = document.createElement("div");
        const pct = round1((100 * count) / totalResp);
        row.className = "fb-palkki";
        row.innerHTML =
          '<div class="rivi"><span class="nimi"></span><span class="maara"></span></div>' +
          '<div class="ura"><div class="tayte"></div></div>';
        row.querySelectorAll("span")[0].textContent = label;
        row.querySelectorAll("span")[1].textContent = `${count} · ${pct}%`;
        row.querySelector(".tayte").style.width = Math.max(8, (count / max) * 100) + "%";
        bars.appendChild(row);
      });
    }

    lastOpenComments = (stats.responses || []).filter((r) => (r.comment || "").trim().length > 0);
    renderOpenComments();

    const tbody = $("inv-table");
    tbody.innerHTML = "";
    (stats.invitations || []).forEach((inv, index) => {
      const tr = document.createElement("tr");
      const status = inv.is_used ? t("used") : inv.is_active ? t("active") : t("inactive");
      tr.innerHTML =
        "<td></td><td></td><td></td><td></td>";
      const tds = tr.querySelectorAll("td");
      tds[0].textContent = String(index + 1);
      tds[1].textContent = status;
      tds[2].textContent = String(inv.reminder_count || 0);
      tds[3].textContent = (inv.created_at || "").slice(0, 10);
      tbody.appendChild(tr);
    });
  }

  function round1(n) {
    return Math.round(n * 10) / 10;
  }

  function renderTemplates(settings) {
    const box = $("template-fields");
    box.innerHTML = "";
    TEMPLATE_KEYS.forEach((key) => {
      const wrap = document.createElement("label");
      wrap.className = "ps-kentta";
      const isBody = key.includes("_body_");
      wrap.innerHTML =
        '<span class="ps-seloste"></span>' +
        (isBody
          ? '<textarea class="ps-tekstialue" rows="6"></textarea>'
          : '<input class="ps-syote" />');
      wrap.querySelector("span").textContent = key;
      const input = wrap.querySelector("textarea, input");
      input.dataset.key = key;
      input.value = settings[key] || "";
      box.appendChild(wrap);
    });
  }

  async function refresh() {
    const stats = await api("/api/admin/stats");
    renderStats(stats);
    const settings = await api("/api/admin/settings");
    $("public-toggle").checked = settings.public_stats_enabled === "1";
    renderTemplates(settings);
  }

  async function loadMetaTargets() {
    const meta = await api("/api/meta");
    const sel = $("invite-target");
    sel.innerHTML = "";
    (meta.targets || []).forEach((name) => {
      const o = document.createElement("option");
      o.value = name;
      o.textContent = name;
      sel.appendChild(o);
    });
  }

  async function trySession() {
    try {
      await api("/api/admin/stats");
      showLoggedIn(true);
      await refresh();
      return true;
    } catch (_) {
      showLoggedIn(false);
      return false;
    }
  }

  async function doLogin() {
    $("login-error").classList.add("hidden");
    try {
      await api("/api/admin/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password: $("password").value }),
      });
      showLoggedIn(true);
      await refresh();
    } catch (err) {
      const left = /(\d+) attempts remaining/.exec(err.message || "");
      $("login-error").textContent =
        err.status === 429 || /Locked|Too many/.test(err.message || "")
          ? t("locked")
          : t("errLogin") + (left ? " " + t("attemptsLeft").replace("{n}", left[1]) : "");
      $("login-error").classList.remove("hidden");
    }
  }

  async function init() {
    applyI18n();
    await loadMetaTargets();
    await trySession();

    $("login-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      await doLogin();
    });

    $("logout-btn").addEventListener("click", async () => {
      try {
        await api("/api/admin/logout", { method: "POST" });
      } catch (_) {}
      showLoggedIn(false);
    });

    $("invite-btn").addEventListener("click", async () => {
      $("invite-msg").classList.add("hidden");
      $("invite-error").classList.add("hidden");
      try {
        const result = await api("/api/admin/send-invitation", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            emails: $("invite-emails").value,
            target: $("invite-target").value,
            lang: $("invite-lang").value,
          }),
        });
        let msg = t("successInvite") + " (" + result.sent + ")";
        if (result.failed_domains && result.failed_domains.length) {
          msg += " · fail: " + result.failed_domains.join(", ");
        }
        $("invite-msg").textContent = msg;
        $("invite-msg").classList.remove("hidden");
        $("invite-emails").value = "";
        await refresh();
      } catch (err) {
        $("invite-error").textContent = err.message;
        $("invite-error").classList.remove("hidden");
      }
    });

    $("save-settings").addEventListener("click", async () => {
      await api("/api/admin/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ public_stats_enabled: $("public-toggle").checked }),
      });
      $("settings-msg").textContent = "OK";
      $("settings-msg").classList.remove("hidden");
    });

    $("save-templates").addEventListener("click", async () => {
      const templates = {};
      document.querySelectorAll("#template-fields [data-key]").forEach((el) => {
        templates[el.dataset.key] = el.value;
      });
      await api("/api/admin/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ templates }),
      });
      $("templates-msg").textContent = "OK";
      $("templates-msg").classList.remove("hidden");
    });

    $("publish-copy-btn").addEventListener("click", async () => {
      const text = formatPublishSummary(lastStats);
      try {
        await navigator.clipboard.writeText(text);
        $("publish-msg").textContent = t("copied");
        $("publish-msg").classList.remove("hidden");
      } catch (_) {
        $("publish-msg").textContent = t("error");
        $("publish-msg").classList.remove("hidden");
      }
    });

    $("copy-comments-btn").addEventListener("click", async () => {
      const text = formatCommentsForAi(lastOpenComments);
      $("comments-export").value = text;
      $("comments-export").classList.remove("hidden");
      try {
        await navigator.clipboard.writeText(text || "");
        $("copy-comments-msg").textContent = t("copied");
        $("copy-comments-msg").classList.remove("hidden");
      } catch (_) {
        $("comments-export").focus();
        $("comments-export").select();
        $("copy-comments-msg").textContent = "Select + Cmd/Ctrl+C";
        $("copy-comments-msg").classList.remove("hidden");
      }
    });

    $("toggle-comments-btn").addEventListener("click", () => {
      commentsExpanded = !commentsExpanded;
      renderOpenComments();
    });
  }

  init();
})();
