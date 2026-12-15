// Owner dashboard. All visitor text is inserted with textContent, never innerHTML.
(function () {
  "use strict";
  const KEY = "easyquery:admin";
  const $ = (id) => document.getElementById(id);
  const STATUSES = ["new", "contacted", "won", "lost"];
  let refreshTimer;

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  // Same safe mini-Markdown as the widget: escape first, then **bold** and "- " lists.
  function formatText(text) {
    const esc = text.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
    const bold = (x) => x.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
    let html = "", inList = false;
    for (const line of esc.split("\n")) {
      const m = line.match(/^\s*[-*•]\s+(.*)$/);
      if (m) { if (!inList) { html += "<ul>"; inList = true; } html += "<li>" + bold(m[1]) + "</li>"; continue; }
      if (inList) { html += "</ul>"; inList = false; }
      html += line.trim() ? "<p>" + bold(line) + "</p>" : "";
    }
    if (inList) html += "</ul>";
    const div = document.createElement("div");
    div.innerHTML = html;
    return div;
  }

  function ago(iso) {
    const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
    if (s < 60) return "just now";
    if (s < 3600) return Math.floor(s / 60) + " min ago";
    if (s < 86400) return Math.floor(s / 3600) + " h ago";
    if (s < 86400 * 7) return Math.floor(s / 86400) + " d ago";
    return new Date(iso).toLocaleDateString();
  }

  async function api(path, opts = {}) {
    const res = await fetch(path, {
      ...opts,
      headers: { "Content-Type": "application/json", "X-Admin-Key": sessionStorage.getItem(KEY) || "" },
    });
    if (res.status === 401) { showLogin("Wrong password."); throw new Error("unauthorized"); }
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || res.statusText);
    return res.json();
  }

  // ---------- login ----------
  function showLogin(msg) {
    clearInterval(refreshTimer);
    sessionStorage.removeItem(KEY);
    $("app").hidden = true;
    $("login").hidden = false;
    $("login-error").textContent = msg || "";
    $("password").focus();
  }

  $("login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    sessionStorage.setItem(KEY, $("password").value);
    try { await load(); start(); } catch (_) { /* showLogin already ran on 401 */ }
  });
  $("logout").addEventListener("click", () => showLogin());

  function start() {
    $("login").hidden = true;
    $("app").hidden = false;
    $("password").value = "";
    clearInterval(refreshTimer);
    refreshTimer = setInterval(() => load().catch(() => {}), 15000);
  }

  // ---------- render ----------
  function renderLeads(leads) {
    const body = $("leads");
    body.replaceChildren();
    $("leads-empty").hidden = leads.length > 0;
    for (const l of leads) {
      const tr = el("tr");
      const name = el("td"); name.append(el("b", null, l.name));
      const contact = el("td");
      if (l.email) { const a = el("a", "link", l.email); a.href = "mailto:" + l.email; contact.append(a); }
      if (l.phone) contact.append(el("span", "sub", l.phone));
      const when = el("td", null, ago(l.created_at)); when.title = new Date(l.created_at).toLocaleString();
      const sel = el("select", "status");
      sel.dataset.s = l.status;
      sel.setAttribute("aria-label", "Status for " + l.name);
      for (const s of STATUSES) { const o = el("option", null, s[0].toUpperCase() + s.slice(1)); o.value = s; sel.append(o); }
      sel.value = l.status;
      sel.addEventListener("change", async () => {
        const prev = sel.dataset.s;
        sel.dataset.s = sel.value;
        try { await api("/api/admin/leads/" + l.id, { method: "PATCH", body: JSON.stringify({ status: sel.value }) }); load(); }
        catch (_) { sel.value = prev; sel.dataset.s = prev; }
      });
      const status = el("td"); status.append(sel);
      if (l.conversation_id) {
        const view = el("button", "btn-ghost", "Chat");
        view.style.cssText = "margin-left:6px;padding:5px 9px;font-size:12.5px";
        view.addEventListener("click", () => openTranscript(l.conversation_id));
        status.append(view);
      }
      tr.append(name, contact, el("td", null, l.interest || "–"), el("td", "note", l.note || ""), when, status);
      body.append(tr);
    }
  }

  function renderUnanswered(items) {
    const ul = $("unanswered");
    ul.replaceChildren();
    $("unanswered-empty").hidden = items.length > 0;
    for (const q of items) {
      const li = el("li");
      const text = el("span", null, "“" + q.question + "”");
      if (q.times > 1) text.append(" ", el("b", "times", "×" + q.times));
      li.append(text, el("time", null, ago(q.created_at)));
      ul.append(li);
    }
  }

  function renderConvs(convs) {
    const ul = $("convs");
    ul.replaceChildren();
    $("convs-empty").hidden = convs.length > 0;
    for (const c of convs) {
      const b = el("button");
      b.type = "button";
      b.append(el("span", null, c.first_question || "(no questions)"));
      const meta = el("span", "meta");
      const left = el("span", null, c.questions + (c.questions === 1 ? " question" : " questions"));
      if (c.has_lead) left.append(" · ", el("span", "tag", "lead"));
      meta.append(left, el("time", null, ago(c.last_at)));
      b.append(meta);
      b.addEventListener("click", () => openTranscript(c.id));
      const li = el("li"); li.append(b); ul.append(li);
    }
  }

  async function openTranscript(id) {
    const t = $("transcript");
    t.replaceChildren(el("p", "muted", "Loading…"));
    $("drawer").hidden = false;
    const data = await api("/api/admin/conversations/" + encodeURIComponent(id));
    t.replaceChildren();
    for (const m of data.messages) {
      const b = el("div", "bubble " + m.role + (m.answered === 0 ? " gap" : ""));
      if (m.role === "assistant") b.append(formatText(m.text)); else b.textContent = m.text;
      b.append(el("small", null, new Date(m.created_at).toLocaleString() + (m.answered === 0 ? " · not in knowledge base" : "")));
      t.append(b);
    }
  }
  $("drawer-close").addEventListener("click", () => { $("drawer").hidden = true; });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") $("drawer").hidden = true; });

  async function load() {
    const d = await api("/api/admin/overview");
    $("biz-name").textContent = d.business;
    document.title = d.business + " · Front desk dashboard";
    const pill = $("mode-pill");
    pill.textContent = d.mode === "ai" ? "AI mode · Gemini" : "Offline mode · FAQ matching";
    pill.classList.toggle("offline", d.mode !== "ai");
    $("k-conv").textContent = d.stats.conversations;
    $("k-q").textContent = d.stats.questions;
    $("k-rate").textContent = d.stats.answer_rate == null ? "–" : d.stats.answer_rate + "%";
    $("k-leads").textContent = d.stats.leads_new;
    $("k-leads-total").textContent = d.stats.leads_total + " total";
    renderLeads(d.leads);
    renderUnanswered(d.unanswered);
    renderConvs(d.conversations);
  }

  // ---------- boot ----------
  fetch("/api/config").then((r) => r.json()).then((c) => { $("demo-hint").hidden = !c.demo_admin; }).catch(() => {});
  if (sessionStorage.getItem(KEY)) {
    load().then(start).catch((e) => { if (e.message !== "unauthorized") showLogin("Couldn't load the dashboard: " + e.message); });
  } else showLogin();
})();
