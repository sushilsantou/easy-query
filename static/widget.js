/*!
 * easy-query chat widget
 * Embed on any website:
 *   <script src="https://YOUR-SERVER/static/widget.js" data-api="https://YOUR-SERVER" defer></script>
 * Optional: data-open="true" opens the chat on load (so does a link ending in #chat).
 */
(function () {
  "use strict";
  if (window.__easyQueryLoaded) return;
  window.__easyQueryLoaded = true;

  const script = document.currentScript;
  const API = ((script && script.dataset.api) || (script ? new URL(script.src).origin : location.origin)).replace(/\/$/, "");
  const STORE_KEY = "easyquery:conversation";
  const state = { cfg: null, convId: localStorage.getItem(STORE_KEY), busy: false, leadShown: false, leadSent: false };

  // ---------- helpers ----------
  function h(tag, attrs, ...children) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === "class") el.className = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else if (v !== false && v != null) el.setAttribute(k, v === true ? "" : v);
    }
    for (const c of children.flat()) if (c != null) el.append(c.nodeType ? c : document.createTextNode(c));
    return el;
  }

  // Tiny, safe Markdown: escape first, then **bold** and "- " bullet lists.
  function formatText(text) {
    const esc = text.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
    const bold = (s) => s.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
    let html = "", inList = false;
    for (const line of esc.split("\n")) {
      const m = line.match(/^\s*[-*•]\s+(.*)$/);
      if (m) {
        if (!inList) { html += "<ul>"; inList = true; }
        html += "<li>" + bold(m[1]) + "</li>";
        continue;
      }
      if (inList) { html += "</ul>"; inList = false; }
      html += line.trim() ? "<p>" + bold(line) + "</p>" : "";
    }
    if (inList) html += "</ul>";
    const div = document.createElement("div");
    div.innerHTML = html;
    return div;
  }

  async function api(path, body) {
    const res = await fetch(API + path, {
      method: body ? "POST" : "GET",
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const detail = Array.isArray(data.detail) ? data.detail.map((d) => d.msg.replace(/^Value error, /, "")).join(" ") : data.detail;
      throw new Error(detail || "Something went wrong. Please try again.");
    }
    return data;
  }

  // ---------- styles (scoped under #eq-root) ----------
  const CSS = `
#eq-root{--eq-p:#D4FF3A;--eq-on:#0E0F12;--eq-acc:#FF5A36;--eq-bg:#14161B;--eq-card:#1D2027;--eq-line:#2A2E38;--eq-text:#F2F4F7;--eq-mut:#9AA1B2;
  position:fixed;right:20px;bottom:20px;z-index:2147483000;font:15px/1.45 "Inter",system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:var(--eq-text)}
#eq-root *{box-sizing:border-box}
#eq-root .eq-launch{display:flex;align-items:center;gap:10px;border:0;cursor:pointer;background:var(--eq-p);color:var(--eq-on);
  font-family:inherit;font-size:15px;font-weight:700;line-height:1;padding:14px 20px 14px 16px;border-radius:999px;box-shadow:0 10px 30px rgba(0,0,0,.35),0 0 0 6px rgba(212,255,58,.12);
  transition:transform .2s ease, box-shadow .2s ease}
#eq-root .eq-launch:hover{transform:translateY(-2px);box-shadow:0 14px 34px rgba(0,0,0,.4),0 0 0 8px rgba(212,255,58,.16)}
#eq-root .eq-launch svg{width:22px;height:22px}
#eq-root .eq-dot{width:9px;height:9px;border-radius:50%;background:var(--eq-acc);box-shadow:0 0 0 3px rgba(255,90,54,.3);animation:eq-pulse 2s infinite}
@keyframes eq-pulse{50%{box-shadow:0 0 0 6px rgba(255,90,54,0)}}
#eq-root .eq-panel{position:absolute;right:0;bottom:0;width:380px;height:min(620px,calc(100vh - 40px));display:flex;flex-direction:column;
  background:var(--eq-bg);border:1px solid var(--eq-line);border-radius:22px;overflow:hidden;box-shadow:0 24px 60px rgba(0,0,0,.5);
  transform-origin:bottom right;animation:eq-in .22s ease}
@keyframes eq-in{from{opacity:0;transform:scale(.92) translateY(10px)}}
#eq-root .eq-head{display:flex;align-items:center;gap:12px;padding:16px 16px 14px;background:linear-gradient(135deg,#1F2430,#14161B);border-bottom:1px solid var(--eq-line)}
#eq-root .eq-avatar{width:40px;height:40px;border-radius:12px;display:grid;place-items:center;background:var(--eq-p);color:var(--eq-on);font-weight:800;font-size:18px}
#eq-root .eq-title{flex:1;min-width:0}
#eq-root .eq-title b{display:block;font-size:15px}
#eq-root .eq-title span{font-size:12.5px;color:var(--eq-mut);display:flex;align-items:center;gap:6px}
#eq-root .eq-title span i{width:7px;height:7px;border-radius:50%;background:#3DDC84;display:inline-block}
#eq-root .eq-x{border:0;background:transparent;color:var(--eq-mut);cursor:pointer;width:34px;height:34px;border-radius:10px;font-size:20px}
#eq-root .eq-x:hover{background:var(--eq-card);color:var(--eq-text)}
#eq-root .eq-log{flex:1;overflow-y:auto;padding:16px;display:flex;flex-direction:column;gap:10px;scroll-behavior:smooth}
#eq-root .eq-msg{max-width:86%;padding:10px 14px;border-radius:16px;word-wrap:break-word}
#eq-root .eq-msg p{margin:0 0 6px}#eq-root .eq-msg p:last-child{margin:0}
#eq-root .eq-msg ul{margin:4px 0 6px;padding-left:18px}#eq-root .eq-msg li{margin:2px 0}
#eq-root .eq-bot{align-self:flex-start;background:var(--eq-card);border-bottom-left-radius:6px}
#eq-root .eq-bot strong{color:var(--eq-p)}
#eq-root .eq-me{align-self:flex-end;background:var(--eq-p);color:var(--eq-on);border-bottom-right-radius:6px;font-weight:500}
#eq-root .eq-src{align-self:flex-start;font-size:11.5px;color:var(--eq-mut);margin:-4px 0 0 4px}
#eq-root .eq-typing{align-self:flex-start;background:var(--eq-card);border-radius:16px;padding:12px 14px;display:flex;gap:4px}
#eq-root .eq-typing i{width:7px;height:7px;border-radius:50%;background:var(--eq-mut);animation:eq-b 1s infinite}
#eq-root .eq-typing i:nth-child(2){animation-delay:.15s}#eq-root .eq-typing i:nth-child(3){animation-delay:.3s}
@keyframes eq-b{50%{transform:translateY(-4px);opacity:.5}}
#eq-root .eq-chips{display:flex;flex-wrap:wrap;gap:8px;padding:0 16px 12px}
#eq-root .eq-chip{border:1px solid var(--eq-line);background:transparent;color:var(--eq-text);border-radius:999px;padding:7px 12px;font:inherit;font-size:13px;cursor:pointer}
#eq-root .eq-chip:hover{border-color:var(--eq-p);color:var(--eq-p)}
#eq-root .eq-cta{align-self:flex-start;border:1px dashed var(--eq-p);background:transparent;color:var(--eq-p);border-radius:12px;padding:8px 12px;font:inherit;font-size:13.5px;font-weight:600;cursor:pointer}
#eq-root .eq-form{align-self:stretch;background:var(--eq-card);border:1px solid var(--eq-line);border-radius:16px;padding:14px;display:grid;gap:8px}
#eq-root .eq-form b{font-size:14px}
#eq-root .eq-form small{color:var(--eq-mut);font-size:12px}
#eq-root .eq-form input,#eq-root .eq-form select,#eq-root .eq-form textarea{width:100%;background:var(--eq-bg);border:1px solid var(--eq-line);color:var(--eq-text);
  border-radius:10px;padding:9px 11px;font:inherit;font-size:14px;outline:none}
#eq-root .eq-form input:focus,#eq-root .eq-form select:focus,#eq-root .eq-form textarea:focus{border-color:var(--eq-p)}
#eq-root .eq-form .eq-row{display:grid;grid-template-columns:1fr 1fr;gap:8px}
#eq-root .eq-form button{border:0;background:var(--eq-p);color:var(--eq-on);font:inherit;font-weight:700;border-radius:10px;padding:10px;cursor:pointer}
#eq-root .eq-form button:disabled{opacity:.6;cursor:wait}
#eq-root .eq-err{color:#FF8A73;font-size:12.5px}
#eq-root .eq-input{display:flex;gap:8px;padding:12px;border-top:1px solid var(--eq-line);background:var(--eq-bg)}
#eq-root .eq-input input{flex:1;background:var(--eq-card);border:1px solid var(--eq-line);color:var(--eq-text);border-radius:12px;padding:11px 14px;font:inherit;outline:none}
#eq-root .eq-input input:focus{border-color:var(--eq-p)}
#eq-root .eq-send{border:0;width:44px;border-radius:12px;background:var(--eq-p);color:var(--eq-on);cursor:pointer;display:grid;place-items:center}
#eq-root .eq-send:disabled{opacity:.5;cursor:not-allowed}
#eq-root .eq-foot{text-align:center;font-size:11px;color:var(--eq-mut);padding:0 0 8px;background:var(--eq-bg)}
#eq-root .eq-foot b{color:var(--eq-text);font-weight:600}
@media (max-width:480px){#eq-root{right:12px;bottom:12px}
  #eq-root .eq-panel{position:fixed;inset:0;width:auto;height:100%;border-radius:0}}`;

  const ICON_CHAT = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a8 8 0 0 1-11.6 7.1L4 20.5l1.4-5A8 8 0 1 1 21 12z"/></svg>';
  const ICON_SEND = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14M13 6l6 6-6 6"/></svg>';

  // ---------- UI ----------
  let root, panel, log, input, sendBtn, chips;

  function svg(markup) { const s = document.createElement("span"); s.innerHTML = markup; s.style.display = "grid"; return s; }

  function scrollDown() { log.scrollTop = log.scrollHeight; }

  function addBubble(text, who) {
    const bubble = who === "me" ? h("div", { class: "eq-msg eq-me" }, text) : h("div", { class: "eq-msg eq-bot" }, formatText(text));
    log.append(bubble);
    scrollDown();
    return bubble;
  }

  function typing(on) {
    const existing = log.querySelector(".eq-typing");
    if (!on) return existing && existing.remove();
    if (!existing) { log.append(h("div", { class: "eq-typing", "aria-label": "typing" }, h("i"), h("i"), h("i"))); scrollDown(); }
  }

  function leadForm(reason) {
    if (state.leadSent) return;
    state.leadShown = true;
    log.querySelectorAll(".eq-form, .eq-cta").forEach((n) => n.remove());
    const err = h("div", { class: "eq-err", role: "alert" });
    const name = h("input", { name: "name", placeholder: "Your name", required: true, autocomplete: "name", maxlength: "100" });
    const email = h("input", { name: "email", type: "email", placeholder: "Email", autocomplete: "email", maxlength: "200" });
    const phone = h("input", { name: "phone", type: "tel", placeholder: "Phone", autocomplete: "tel", maxlength: "40" });
    const interest = h("select", { name: "interest" }, (state.cfg.lead_interests || []).map((i) => h("option", {}, i)));
    if (reason === "unanswered") interest.value = "Something else";
    const note = h("textarea", { name: "note", rows: "2", placeholder: "Anything we should know? (optional)", maxlength: "1000" });
    const submit = h("button", { type: "submit" }, "Send to the team");
    const form = h("form", { class: "eq-form" },
      h("b", {}, reason === "unanswered" ? "Let the team get back to you" : "Get started with " + state.cfg.name),
      h("small", {}, "Leave an email or phone number. No payment details needed."),
      name, h("div", { class: "eq-row" }, email, phone), interest, note, err, submit);
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      err.textContent = "";
      submit.disabled = true; submit.textContent = "Sending…";
      try {
        const res = await api("/api/leads", {
          conversation_id: state.convId, name: name.value, email: email.value, phone: phone.value,
          interest: interest.value, note: note.value || null,
        });
        state.leadSent = true;
        form.remove();
        addBubble("✅ " + res.message, "bot");
      } catch (ex) {
        err.textContent = ex.message;
        submit.disabled = false; submit.textContent = "Send to the team";
      }
    });
    log.append(form);
    scrollDown();
    name.focus();
  }

  function offerTeam() {
    if (state.leadSent) return;
    log.querySelectorAll(".eq-cta").forEach((n) => n.remove());
    log.append(h("button", { class: "eq-cta", type: "button", onclick: () => leadForm("unanswered") }, "Have the team get back to me →"));
    scrollDown();
  }

  async function send(text) {
    text = (text || "").trim();
    if (!text || state.busy) return;
    state.busy = true; sendBtn.disabled = true;
    chips.remove();
    addBubble(text, "me");
    input.value = "";
    typing(true);
    try {
      const res = await api("/api/chat", { message: text, conversation_id: state.convId });
      state.convId = res.conversation_id;
      localStorage.setItem(STORE_KEY, state.convId);
      typing(false);
      addBubble(res.answer, "bot");
      if (res.lead_intent && !state.leadSent) leadForm("lead");
      else if (!res.answered) offerTeam();
    } catch (ex) {
      typing(false);
      addBubble("⚠️ " + ex.message, "bot");
    } finally {
      state.busy = false; sendBtn.disabled = false; input.focus();
    }
  }

  function openPanel() {
    root.querySelector(".eq-launch").style.display = "none";
    panel.style.display = "flex";
    input.focus();
    scrollDown();
  }

  function closePanel() {
    panel.style.display = "none";
    root.querySelector(".eq-launch").style.display = "flex";
  }

  function build(cfg) {
    state.cfg = cfg;
    document.head.append(h("style", {}, CSS));
    root = h("div", { id: "eq-root" });
    const b = cfg.brand || {};
    if (b.primary) root.style.setProperty("--eq-p", b.primary);
    if (b.on_primary) root.style.setProperty("--eq-on", b.on_primary);
    if (b.accent) root.style.setProperty("--eq-acc", b.accent);
    if (b.surface) root.style.setProperty("--eq-bg", b.surface);

    const launch = h("button", { class: "eq-launch", type: "button", "aria-label": "Open chat", onclick: openPanel },
      svg(ICON_CHAT), "Ask " + cfg.assistant_name, h("span", { class: "eq-dot" }));

    log = h("div", { class: "eq-log", "aria-live": "polite" });
    chips = h("div", { class: "eq-chips" }, (cfg.quick_replies || []).map((q) =>
      h("button", { class: "eq-chip", type: "button", onclick: () => send(q) }, q)));
    input = h("input", { placeholder: "Type your question…", "aria-label": "Your message", maxlength: "500", autocomplete: "off" });
    sendBtn = h("button", { class: "eq-send", type: "submit", "aria-label": "Send" }, svg(ICON_SEND));
    const form = h("form", { class: "eq-input" }, input, sendBtn);
    form.addEventListener("submit", (e) => { e.preventDefault(); send(input.value); });

    panel = h("div", { class: "eq-panel", role: "dialog", "aria-label": cfg.name + " chat" },
      h("div", { class: "eq-head" },
        h("div", { class: "eq-avatar" }, cfg.assistant_name.charAt(0)),
        h("div", { class: "eq-title" }, h("b", {}, cfg.assistant_name + " · " + cfg.name),
          h("span", {}, h("i"), cfg.mode === "ai" ? "AI assistant · replies instantly" : "Assistant · replies instantly")),
        h("button", { class: "eq-x", type: "button", "aria-label": "Close chat", onclick: closePanel }, "×")),
      log, chips, form,
      h("div", { class: "eq-foot" }, "Powered by ", h("b", {}, "easy-query")));
    panel.style.display = "none";
    addBubble(cfg.greeting, "bot");

    root.append(launch, panel);
    document.body.append(root);
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && panel.style.display !== "none") closePanel(); });
    window.easyQuery = { open: openPanel, close: closePanel, ask: (q) => { openPanel(); send(q); } };
    if ((script && script.dataset.open === "true") || location.hash === "#chat") openPanel();
    window.addEventListener("hashchange", () => { if (location.hash === "#chat") openPanel(); });
  }

  function start() {
    api("/api/config").then(build).catch((e) => console.warn("[easy-query] could not load:", e.message));
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
