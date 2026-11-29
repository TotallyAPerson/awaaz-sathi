/* Awaaz Sathi staff web app. Talks only to our own backend; the Eidos key never reaches the browser. */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const ME = { mode: "demo", request_types: {}, limits: { enroll: [15, 60], verify: [3, 60] }, thresholds: {} };
let CLIPS = [];
let RESIDENTS = [];
/* Languages a caller may speak (for the transcript). Names are shown in their own script. */
const CALLER_LANGS = [["en", "English"], ["hi", "हिन्दी"], ["kn", "ಕನ್ನಡ"], ["ta", "தமிழ்"], ["te", "తెలుగు"],
  ["ml", "മലയാളം"], ["mr", "मराठी"], ["bn", "বাংলা"], ["gu", "ગુજરાતી"], ["pa", "ਪੰਜਾਬੀ"], ["or", "ଓଡ଼ିଆ"], ["ur", "اردو"],
  ["as", "অসমীয়া"], ["kok", "कोंकणी"], ["mai", "मैथिली"], ["ne", "नेपाली"]];
const langName = (code) => (CALLER_LANGS.find(([c]) => c === code) || [code, code || ""])[1];

/* ------------------------------------------------------------------ preferences: language + large text */
const store = {
  get(k, d) { try { return localStorage.getItem(k) ?? d; } catch (_) { return d; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch (_) { /* private mode */ } },
};
let LANG = store.get("awaaz.lang", "en");
if (!I18N[LANG]) LANG = "en";

function t(key, vars = {}) {
  let s = (I18N[LANG] && I18N[LANG][key]) ?? I18N.en[key] ?? key;
  for (const [k, v] of Object.entries(vars)) s = s.split("{" + k + "}").join(v);
  return s;
}
const tE = (key, vars) => esc(t(key, vars));

function applyStaticText() {
  document.documentElement.lang = LANG;
  document.documentElement.dir = LANG === "ur" ? "rtl" : "ltr";
  $$("[data-i18n]").forEach((el) => { el.textContent = t(el.dataset.i18n); });
  $$("[data-i18n-ph]").forEach((el) => { el.placeholder = t(el.dataset.i18nPh); });
}
function mountPrefs() {
  $$(".prefs-slot").forEach((slot) => {
    slot.innerHTML = $("#prefsTpl").innerHTML;
    const sel = $(".lang-select", slot);
    sel.value = LANG;
    sel.addEventListener("change", () => setLang(sel.value));
    $(".large-toggle", slot).addEventListener("click", () => setLarge(!document.documentElement.classList.contains("large")));
  });
  setLarge(store.get("awaaz.large", "0") === "1");
}
function setLang(lang) {
  LANG = lang; store.set("awaaz.lang", lang);
  $$(".lang-select").forEach((s) => { s.value = lang; });
  applyStaticText();
  if (!$("#app").classList.contains("hidden")) { renderMode(); fillRequestTypes(); remountAudioInputs(); if (!LIVE) show(CURRENT); else $("#pageTitle").textContent = t(TITLES[CURRENT]); }
}
function setLarge(on) {
  document.documentElement.classList.toggle("large", on);
  store.set("awaaz.large", on ? "1" : "0");
  $$(".large-toggle").forEach((b) => b.setAttribute("aria-pressed", on ? "true" : "false"));
}

/* ------------------------------------------------------------------ api */
async function api(path, opts = {}) {
  const o = { credentials: "same-origin", ...opts };
  if (o.json) { o.method = o.method || "POST"; o.headers = { "Content-Type": "application/json" }; o.body = JSON.stringify(o.json); delete o.json; }
  const res = await fetch(path, o);
  let data = {};
  try { data = await res.json(); } catch (_) { /* empty body */ }
  if (res.status === 401 && path !== "/api/login") showLogin();
  if (!res.ok) {
    // Prefer a translated message when the server sends a known code.
    const key = data.code && (I18N.en["e_" + data.code] ? "e_" + data.code : I18N.en["reason_" + data.code] ? "reason_" + data.code : null);
    const e = new Error(key && LANG !== "en" ? t(key) : (data.error || `Request failed (${res.status})`));
    e.data = data; throw e;
  }
  return data;
}

const OUTCOME_ICON = { match: "✓", no_match: "✕", review: "!" };
const outLabel = (o, short) => o === "review" && short ? t("out_review_short") : t("out_" + o);
const rtLabel = (k) => t("rt_" + (k || "checkin"));
function reasonText(code, fallback) { return code && I18N.en["reason_" + code] ? t("reason_" + code) : (fallback || ""); }

/* ------------------------------------------------------------------ boot & auth */
async function boot() {
  const me = await api("/api/me");
  if (!me.signed_in) return showLogin();
  Object.assign(ME, me);
  $("#login").classList.add("hidden");
  $("#app").classList.remove("hidden");
  $("#staffName").textContent = me.staff.display_name;
  $("#staffInitial").textContent = me.staff.display_name.trim()[0] || "?";
  renderMode();
  fillRequestTypes();
  CLIPS = await api("/api/demo/clips");
  remountAudioInputs();
  show("dashboard");
}
function showLogin() {
  $("#app").classList.add("hidden");
  $("#login").classList.remove("hidden");
}
$("#loginForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = new FormData(e.target);
  $("#loginError").textContent = "";
  try { await api("/api/login", { json: { username: f.get("username"), password: f.get("password") } }); boot(); }
  catch (err) { $("#loginError").textContent = err.message; }
});
$("#logoutBtn").addEventListener("click", async () => { await api("/api/logout", { method: "POST" }); showLogin(); });

function renderMode() {
  const b = $("#modeBadge");
  b.className = "mode-pill " + ME.mode;
  b.textContent = ME.mode === "live" ? t("mode_live") : t("mode_demo");
  b.title = ME.key_configured ? t("mode_switch_hint") : t("mode_demo_only");
  $("#demoBanner").classList.toggle("hidden", ME.mode !== "demo");
}
$("#modeBadge").addEventListener("click", async () => {
  try { const r = await api("/api/mode", { json: { mode: ME.mode === "live" ? "demo" : "live" } }); ME.mode = r.mode; renderMode(); refresh(); }
  catch (err) { alertBox(err.message); }
});
function fillRequestTypes() {
  $$(".rt-select").forEach((sel) => {
    const prev = sel.value;
    sel.innerHTML = Object.keys(ME.request_types).map((k) => `<option value="${k}">${esc(rtLabel(k))}</option>`).join("");
    if (prev) sel.value = prev;
  });
  $$(".caller-lang").forEach((sel) => {
    const prev = sel.value;
    sel.innerHTML = `<option value="">${tE("lang_auto")}</option>` + CALLER_LANGS.map(([c, n]) => `<option value="${c}">${esc(n)}</option>`).join("");
    sel.value = prev || "";
  });
}

/* ------------------------------------------------------------------ navigation */
let CURRENT = "dashboard";
const TITLES = { dashboard: "today", live: "live_title", verify: "verify_title", queue: "queue_title", residents: "residents_title", history: "history_title", calibration: "cal_title" };
$$("#nav button").forEach((b) => b.addEventListener("click", () => show(b.dataset.view)));
function show(view) {
  if (LIVE && view !== "live" && !confirmLeaveLive()) return;
  CURRENT = view;
  $$("#nav button").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  $$(".view").forEach((v) => v.classList.toggle("hidden", v.id !== "view-" + view));
  $("#pageTitle").textContent = t(TITLES[view]);
  refresh();
  window.scrollTo(0, 0);
}
function refresh() {
  ({ dashboard: loadDashboard, live: loadLive, verify: loadVerify, queue: loadQueue, residents: loadResidents, history: loadHistory, calibration: loadCalibration })[CURRENT]();
  updateQueueCount();
}

/* ------------------------------------------------------------------ audio input (record / upload / demo clip) */
class AudioInput {
  constructor(root, kind, opts = {}) {
    this.root = root; this.kind = kind; this.blob = null; this.filename = null; this.clip = null; this.qualityOk = false;
    this.onChange = opts.onChange || (() => {});
    root.innerHTML = $("#audioInputTpl").innerHTML;
    $$("[data-i18n]", root).forEach((el) => { el.textContent = t(el.dataset.i18n); });
    this.src = "record";
    $$(".tabs button", root).forEach((b) => b.addEventListener("click", () => this.setSrc(b.dataset.src)));
    const [lo, hi] = ME.limits[kind];
    $(".rec-hint", root).textContent = t(kind === "enroll" ? "rec_hint_enroll" : "rec_hint_verify", { lo, hi });
    $(".rec-btn", root).addEventListener("click", () => this.toggleRecord());
    $("input[type=file]", root).addEventListener("change", (e) => { const f = e.target.files[0]; if (f) this.setBlob(f, f.name); });
    const sel = $(".demo-select", root);
    const clips = CLIPS.filter((c) => c.use === kind).concat(CLIPS.filter((c) => c.use !== kind));
    sel.innerHTML = `<option value="">${tE("choose_clip")}</option>` + clips.map((c) =>
      `<option value="${esc(c.file)}">${c.use === kind ? "" : tE("clip_other_use", { use: t("use_" + c.use) }) + " "}${esc(c.title)} · ${c.seconds}s · ${esc(c.speaker_label)}</option>`).join("");
    sel.addEventListener("change", () => this.setClip(sel.value));
  }
  setSrc(src) {
    this.src = src;
    $$(".tabs button", this.root).forEach((b) => b.classList.toggle("active", b.dataset.src === src));
    $$(".src", this.root).forEach((d) => d.classList.toggle("hidden", !d.classList.contains("src-" + src)));
    this.reset();
  }
  reset() {
    this.blob = null; this.clip = null; this.qualityOk = false;
    $(".preview", this.root).classList.add("hidden");
    $(".quality", this.root).innerHTML = "";
    if (this.src !== "demo") $(".demo-select", this.root).value = "";
    this.onChange();
  }
  async toggleRecord() {
    const btn = $(".rec-btn", this.root), label = $(".rec-label", this.root);
    if (this.rec && this.rec.state === "recording") { this.rec.stop(); return; }
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } }); }
    catch (_) { $(".quality", this.root).innerHTML = `<span class="q-bad">${tE("mic_blocked")}</span>`; return; }
    const chunks = [];
    const mime = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"].find((m) => window.MediaRecorder && MediaRecorder.isTypeSupported(m)) || "";
    this.rec = new MediaRecorder(stream, mime ? { mimeType: mime } : {});
    const started = Date.now(), max = ME.limits[this.kind][1];
    this.rec.ondataavailable = (e) => e.data.size && chunks.push(e.data);
    this.rec.onstop = () => {
      clearInterval(this.timer); stream.getTracks().forEach((tr) => tr.stop());
      btn.classList.remove("recording"); label.textContent = t("rec_again");
      const type = this.rec.mimeType || "audio/webm";
      const ext = type.includes("ogg") ? "ogg" : type.includes("mp4") ? "m4a" : "webm";
      const raw = new Blob(chunks, { type });
      // Send a plain 16 kHz WAV: every server-side check (Eidos, pitch, transcript) can read it.
      toWav16k(raw).then((wav) => this.setBlob(wav, "recording.wav")).catch(() => this.setBlob(raw, "recording." + ext));
    };
    this.reset();
    this.rec.start(250);
    btn.classList.add("recording"); label.textContent = t("stop_rec");
    this.timer = setInterval(() => {
      const s = (Date.now() - started) / 1000;
      $(".rec-timer", this.root).textContent = s.toFixed(1) + " s";
      if (s >= max - 0.5) this.rec.stop();
    }, 100);
  }
  setBlob(blob, name) {
    this.blob = blob; this.filename = name; this.clip = null;
    const a = $(".preview", this.root); a.src = URL.createObjectURL(blob); a.classList.remove("hidden");
    this.check(blob.arrayBuffer());
  }
  setClip(file) {
    this.reset();
    if (!file) return;
    this.clip = file;
    const a = $(".preview", this.root); a.src = "/demo_clips/" + encodeURIComponent(file); a.classList.remove("hidden");
    this.check(fetch(a.src).then((r) => r.arrayBuffer()), CLIPS.find((c) => c.file === file));
  }
  /* Recording-quality check: duration, loudness and an estimate of seconds containing speech. */
  async check(bufPromise, meta) {
    const q = $(".quality", this.root);
    q.textContent = t("checking_rec");
    const [lo, hi] = ME.limits[this.kind];
    const minSpeech = this.kind === "enroll" ? 10 : 2;
    try {
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      const audio = await ctx.decodeAudioData(await bufPromise);
      ctx.close();
      const data = audio.getChannelData(0), sr = audio.sampleRate, win = Math.floor(sr * 0.03);
      let peak = 0, sumSq = 0; const rms = [];
      for (let i = 0; i + win <= data.length; i += win) {
        let s = 0; for (let j = i; j < i + win; j++) { const v = data[j]; s += v * v; if (Math.abs(v) > peak) peak = Math.abs(v); }
        sumSq += s; rms.push(Math.sqrt(s / win));
      }
      const overall = Math.sqrt(sumSq / Math.max(1, data.length));
      const floor = [...rms].sort((a, b) => a - b)[Math.floor(rms.length * 0.1)] || 0;
      const speech = rms.filter((r) => r > Math.max(0.01, floor * 3)).length * 0.03;
      const d = audio.duration.toFixed(1), s = speech.toFixed(0);
      const issues = [], warns = [];
      if (audio.duration < lo) issues.push(t("q_too_short", { d, lo }));
      if (audio.duration > hi) issues.push(t("q_too_long", { d, hi }));
      if (peak < 0.02) issues.push(t("q_silent"));
      else if (speech < minSpeech) warns.push(t("q_little_speech", { s, min: minSpeech }));
      if (peak > 0.99) warns.push(t("q_clipping"));
      if (overall < 0.015 && peak >= 0.02) warns.push(t("q_quiet"));
      this.qualityOk = issues.length === 0;
      q.innerHTML = (issues.length ? `<span class="q-bad">✕ ${esc(issues.join(" "))}</span>` : `<span class="q-ok">✓ ${tE("q_ok", { d, s })}</span>`)
        + (warns.length ? `<br><span class="q-warn">⚠ ${esc(warns.join(" "))}</span>` : "")
        + (meta ? `<br><span class="hint">${esc(meta.note)}</span>` : "");
      if (!this.qualityOk && this.kind === "verify" && meta) {
        this.qualityOk = true; // demo: allow sending a bad clip to show how a failed check is handled
        q.innerHTML += `<br><span class="hint">${tE("q_demo_send")}</span>`;
      }
    } catch (_) {
      this.qualityOk = true; // the browser could not decode it; let the server and Eidos judge
      q.innerHTML = `<span class="q-warn">${tE("q_cant_analyse")}</span>`;
    }
    this.onChange();
  }
  hasAudio() { return !!(this.blob || this.clip); }
  appendTo(fd) {
    if (this.clip) fd.append("demo_clip", this.clip);
    else if (this.blob) fd.append("file", this.blob, this.filename);
  }
}
async function toWav16k(blob) {
  const dec = new (window.AudioContext || window.webkitAudioContext)();
  const audio = await dec.decodeAudioData(await blob.arrayBuffer()); dec.close();
  const off = new OfflineAudioContext(1, Math.ceil(audio.duration * 16000), 16000);
  const src = off.createBufferSource(); src.buffer = audio; src.connect(off.destination); src.start();
  const data = (await off.startRendering()).getChannelData(0);
  const buf = new ArrayBuffer(44 + data.length * 2), v = new DataView(buf);
  const w = (o, str) => [...str].forEach((ch, i) => v.setUint8(o + i, ch.charCodeAt(0)));
  w(0, "RIFF"); v.setUint32(4, 36 + data.length * 2, true); w(8, "WAVEfmt "); v.setUint32(16, 16, true);
  v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, 16000, true); v.setUint32(28, 32000, true);
  v.setUint16(32, 2, true); v.setUint16(34, 16, true); w(36, "data"); v.setUint32(40, data.length * 2, true);
  for (let i = 0; i < data.length; i++) { const x = Math.max(-1, Math.min(1, data[i])); v.setInt16(44 + i * 2, x < 0 ? x * 0x8000 : x * 0x7fff, true); }
  return new Blob([buf], { type: "audio/wav" });
}
let verifyInput, calInput;
function remountAudioInputs() {
  verifyInput = new AudioInput($("#verifyForm .audio-input"), "verify");
  calInput = new AudioInput($("#calAudio"), "verify");
}

/* ------------------------------------------------------------------ dashboard */
async function loadDashboard() {
  const [d, hist] = await Promise.all([api("/api/dashboard"), api("/api/verifications")]);
  const td = d.today;
  $("#stats").innerHTML = [
    ["", d.totals.residents, "stat_residents"],
    ["", `${d.totals.enrolled}/${d.totals.contacts}`, "stat_enrolled"],
    ["match", td.match || 0, "stat_match"],
    ["no_match", td.no_match || 0, "stat_nomatch"],
    ["review", td.review || 0, "stat_review"],
  ].map(([c, n, l]) => `<div class="stat ${c}"><div class="n">${n}</div><div class="l">${tE(l)}</div></div>`).join("");
  const alerts = d.alerts.map((a) => `<div class="alert"><span class="ico">⛔</span><div>${tE("alert_failed", { n: a.n, contact: a.contact_name, resident: a.resident_name, time: a.last_at })}</div></div>`);
  if (d.pending_reviews) alerts.push(`<div class="alert soft"><span class="ico">⚠️</span><div>${tE("alert_pending", { n: d.pending_reviews })} <a href="#" id="toHistory">${tE("open_queue")}</a></div></div>`);
  $("#alerts").innerHTML = alerts.join("") || `<p class="empty">${tE("nothing_attention")}</p>`;
  const th = $("#toHistory"); if (th) th.onclick = (e) => { e.preventDefault(); show("queue"); };
  $("#recent").innerHTML = historyTable(hist.slice(0, 5), false);
}
$("#seedBtn").addEventListener("click", async () => {
  const r = await api("/api/demo/seed", { method: "POST" });
  alertBox(t(r.created ? "seeded_msg" : "seed_exists"));
  refresh();
});

/* ------------------------------------------------------------------ residents & contacts */
async function loadResidents() {
  RESIDENTS = await api("/api/residents");
  $("#residentList").innerHTML = RESIDENTS.map((r) => `
    <div class="card">
      <div class="resident-head"><h2>${esc(r.name)} <span class="muted">· ${esc(r.room || t("no_room"))}</span></h2>
        <button class="btn small" data-add-contact="${r.id}">+ ${tE("add_contact_btn")}</button></div>
      ${r.contacts.length ? r.contacts.map(contactRow).join("") : `<p class="empty">${tE("no_contacts")}</p>`}
    </div>`).join("") || `<div class="card empty">${tE("no_residents")}</div>`;
  $$("[data-add-contact]").forEach((b) => b.onclick = () => addContactModal(+b.dataset.addContact));
  $$("[data-enroll]").forEach((b) => b.onclick = () => enrollModal(+b.dataset.enroll));
  $$("[data-remove]").forEach((b) => b.onclick = () => removeContact(+b.dataset.remove));
  $$("[data-edit]").forEach((b) => b.onclick = () => editContactModal(+b.dataset.edit));
  $$("[data-check]").forEach((b) => b.onclick = async () => { show("live"); await loadLive(); $("#liveContact").value = b.dataset.check; });
}
function findContact(id) { for (const r of RESIDENTS) for (const c of r.contacts) if (c.id === id) return { ...c, resident: r }; return null; }
function contactRow(c) {
  const consent = c.consent_given ? `<span class="badge ok">${tE("consent_by", { name: c.consent_by })}</span>` : `<span class="badge warn">${tE("no_consent")}</span>`;
  const enrolled = c.enrolled
    ? `<span class="badge ok">${tE("voice_enrolled", { n: c.enrolled_samples })}</span> <span class="badge ${c.eidos_mode}">${esc(t("mode_" + c.eidos_mode))}</span>`
    : `<span class="badge grey">${tE("not_enrolled")}</span>`;
  return `<div class="contact">
    <div class="initial" aria-hidden="true">${esc((c.name || "?").trim()[0])}</div>
    <div><div class="name">${esc(c.name)} <span class="muted">· ${esc(c.relationship || t("contact_word"))}</span></div>
      <div class="hint">${tE("callback_on_file", { phone: c.phone_on_file || t("not_set") })}</div>
      <div class="tags">${consent} ${enrolled}</div></div>
    <div class="actions">
      <button class="btn small ${c.enrolled ? "" : "accent"}" data-enroll="${c.id}">${tE(c.enrolled ? "add_sample" : "enroll_voice")}</button>
      ${c.enrolled ? `<button class="btn small" data-check="${c.id}">${tE("check_caller")}</button>` : ""}
      <button class="btn small ghost" data-edit="${c.id}">${tE("edit")}</button>
      <button class="btn small danger" data-remove="${c.id}">${tE("remove")}</button>
    </div></div>`;
}
$("#residentForm").addEventListener("submit", async (e) => {
  e.preventDefault(); const f = new FormData(e.target);
  try { await api("/api/residents", { json: { name: f.get("name"), room: f.get("room") } }); e.target.reset(); loadResidents(); }
  catch (err) { alertBox(err.message); }
});
function addContactModal(rid) {
  modal(`<h2>${tE("add_contact_title")}</h2>
    <form id="contactForm">
      <label>${tE("full_name")} <input name="name" required></label>
      <label>${tE("relationship")} <input name="relationship" placeholder="${tE("relationship_ph")}"></label>
      <label>${tE("phone_on_file")} <input name="phone" placeholder="+91 …"></label>
      <div class="modal-actions"><button type="button" class="btn ghost" data-close>${tE("cancel")}</button><button class="btn primary">${tE("save_contact")}</button></div>
    </form>`);
  $("#contactForm").onsubmit = async (e) => {
    e.preventDefault();
    try { await api(`/api/residents/${rid}/contacts`, { json: Object.fromEntries(new FormData(e.target)) }); closeModal(); loadResidents(); }
    catch (err) { alertBox(err.message); }
  };
}
function editContactModal(cid) {
  const c = findContact(cid);
  modal(`<h2>${tE("edit_title", { name: c.name })}</h2>
    <form id="editForm">
      <label>${tE("relationship")} <input name="relationship" value="${esc(c.relationship)}"></label>
      <label>${tE("phone_on_file")} <input name="phone" value="${esc(c.phone_on_file)}"></label>
      <div class="modal-actions"><button type="button" class="btn ghost" data-close>${tE("cancel")}</button><button class="btn primary">${tE("save")}</button></div>
    </form>`);
  $("#editForm").onsubmit = async (e) => {
    e.preventDefault();
    await api(`/api/contacts/${cid}`, { method: "PATCH", json: Object.fromEntries(new FormData(e.target)) });
    closeModal(); loadResidents();
  };
}
function removeContact(cid) {
  const c = findContact(cid);
  modal(`<h2>${tE("remove_title", { name: c.name })}</h2>
    <p>${tE("remove_body", { resident: c.resident.name })} ${c.enrolled ? `<b>${tE("remove_body_voice")}</b>` : ""}</p>
    <div class="modal-actions"><button class="btn ghost" data-close>${tE("cancel")}</button><button class="btn danger" id="confirmRemove">${tE("remove_btn")}</button></div>`);
  $("#confirmRemove").onclick = async () => {
    try { const r = await api(`/api/contacts/${cid}`, { method: "DELETE" }); closeModal(); if (r.warning) alertBox(r.warning); loadResidents(); }
    catch (err) { alertBox(err.message); }
  };
}
function enrollModal(cid, known) {
  const c = known || findContact(cid);
  if (!c.consent_given) {
    modal(`<h2>${tE("consent_title", { name: c.name })}</h2>
      <div class="consent-text"><p><b>${tE("consent_read")}</b></p><p>“${tE("consent_text", { resident: c.resident.name })}”</p></div>
      <form id="consentForm">
        <label class="check"><input type="checkbox" name="agreed" required> ${tE("consent_agree")}</label>
        <label>${tE("consent_by_label")} <input name="consent_by" value="${esc(c.name)}" required></label>
        <div class="modal-actions"><button type="button" class="btn ghost" data-close>${tE("cancel")}</button><button class="btn primary">${tE("consent_continue")}</button></div>
      </form>`);
    $("#consentForm").onsubmit = async (e) => {
      e.preventDefault(); const f = new FormData(e.target);
      try {
        await api(`/api/contacts/${cid}/consent`, { json: { agreed: !!f.get("agreed"), consent_by: f.get("consent_by") } });
        Object.assign(c, { consent_given: 1, consent_by: f.get("consent_by"), consent_at: t("just_now") });
        enrollModal(cid, c); loadResidents();
      } catch (err) { alertBox(err.message); }
    };
    return;
  }
  modal(`<h2>${tE("enroll_title", { name: c.name })}</h2>
    <p class="hint">${tE("consent_recorded", { by: c.consent_by, at: c.consent_at })} ${c.enrolled ? tE("adds_sample", { n: c.enrolled_samples + 1 }) : ""}</p>
    <div class="audio-input" id="enrollAudio"></div>
    <p id="enrollMsg"></p>
    <div class="modal-actions"><button class="btn ghost" data-close>${tE("close")}</button><button class="btn primary" id="enrollBtn" disabled>${tE("send_eidos")}</button></div>`);
  const input = new AudioInput($("#enrollAudio"), "enroll", { onChange: () => { $("#enrollBtn").disabled = !(input.hasAudio() && input.qualityOk); } });
  if (ME.mode === "demo") input.setSrc("demo");
  $("#enrollBtn").onclick = async () => {
    const btn = $("#enrollBtn"); btn.disabled = true; btn.textContent = t("enrolling");
    const fd = new FormData(); input.appendTo(fd);
    try {
      const r = await api(`/api/contacts/${cid}/enroll`, { method: "POST", body: fd });
      $("#enrollMsg").innerHTML = `<span class="badge ok">${tE("enrolled_badge")}</span> ${tE("enrolled_msg", { n: r.samples, s: r.quality ? r.quality.speech_seconds : "?" })} ${r.simulated ? `<span class="badge demo">${tE("simulated")}</span>` : ""}<br><span class="hint">${tE("request_id")}: <code class="mono">${esc(r.request_id)}</code></span>`;
      btn.textContent = t("done"); loadResidents();
    } catch (err) {
      $("#enrollMsg").innerHTML = `<span class="error">${esc(err.message)}</span>`;
      btn.disabled = false; btn.textContent = t("send_eidos");
    }
  };
}

/* ------------------------------------------------------------------ verify */
function enrolledOptions(sel, placeholderKey) {
  const prev = sel.value;
  const groups = RESIDENTS.map((r) => {
    const opts = r.contacts.filter((c) => c.enrolled).map((c) => `<option value="${c.id}">${esc(c.name)} (${esc(c.relationship || t("contact_word"))})${c.eidos_mode !== ME.mode ? " · " + esc(t("enrolled_in_mode", { mode: t("mode_" + c.eidos_mode) })) : ""}</option>`).join("");
    return opts ? `<optgroup label="${esc(r.name)} · ${esc(r.room || "")}">${opts}</optgroup>` : "";
  }).join("");
  sel.innerHTML = groups ? `<option value="">${tE(placeholderKey)}</option>` + groups : `<option value="">${tE("no_enrolled")}</option>`;
  if (prev) sel.value = prev;
}
async function loadVerify() {
  RESIDENTS = await api("/api/residents");
  enrolledOptions($("#verifyContact"), "choose_claimed");
  if (ME.mode === "demo" && verifyInput.src === "record" && !verifyInput.hasAudio()) verifyInput.setSrc("demo");
}
$("#verifyForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!$("#verifyContact").value) return alertBox(t("need_contact"));
  if (!verifyInput.hasAudio()) return alertBox(t("need_audio"));
  const fd = new FormData();
  fd.append("contact_id", $("#verifyContact").value);
  fd.append("request_type", $("#verifyRequest").value);
  fd.append("caller_lang", $("#verifyLang").value);
  verifyInput.appendTo(fd);
  const btn = $("#verifyBtn"); btn.disabled = true; btn.textContent = t("checking");
  $("#verifyResult").innerHTML = "";
  try { renderResult(await api("/api/verify", { method: "POST", body: fd }), $("#verifyResult")); }
  catch (err) { alertBox(err.message); }
  finally { btn.disabled = false; btn.textContent = t("check_voice"); }
});

/* score scale used by the result bar and the calibration chart */
const SCALE = { min: -0.2, max: 1 };
const pct = (v) => Math.max(0, Math.min(100, ((v - SCALE.min) / (SCALE.max - SCALE.min)) * 100));
function simBar(sim) {
  if (sim === null || sim === undefined) return "";
  const th = ME.thresholds, lo = pct(th.borderline_no_match_above), hi = pct(th.weak_match_below);
  return `<div><b>${tE("similarity_label")}: ${sim.toFixed(3)}</b> <span class="hint">(${tE("similarity_hint")})</span>
    <div class="simbar" aria-hidden="true"><span class="z n" style="width:${lo}%"></span><span class="z r" style="width:${hi - lo}%"></span><span class="z m" style="width:${100 - hi}%"></span>
      <span class="pin" style="left:calc(${pct(sim)}% - 3px)"></span></div></div>`;
}
function renderResult(r, target) {
  const g = r.guidance, req = rtLabel(g.request_type);
  target.innerHTML = `
    <div class="result ${r.outcome}">
      <div class="result-head"><span class="icon">${OUTCOME_ICON[r.outcome]}</span>
        <span class="verdict">${tE("out_" + r.outcome)}</span>
        ${r.simulated ? `<span class="badge demo">${tE("simulated")}</span>` : `<span class="badge live">${tE("live")}</span>`}</div>
      <div class="result-body">
        <p class="claim">${tE("claims_to_be", { contact: r.contact, rel: r.relationship || t("contact_word"), resident: r.resident })} · ${tE("request_is", { req })}</p>
        <p>${esc(reasonText(r.reason_code, r.reason))}${r.early ? ` <span class="badge live">${tE("decided_early")}</span>` : ""}</p>
        ${simBar(r.similarity)}
        <div class="signal-row">${riskBadge(r.risk, r.risk_level)}${dfChip(r.deepfake)}${ageChip(r.age)}${r.channel === "live" || r.stream_id ? `<span class="badge live">${tE("ch_live")}</span>` : ""}</div>
        ${transcriptBlock(r.transcript, r.topics)}
        <div class="reminder">⚖ ${tE("reminder")}</div>
        <h2>${tE("what_now")}</h2>
        <ol>${g.steps.map((s) => `<li>${tE(s, { req: req.toLowerCase() })}</li>`).join("")}</ol>
        ${r.phone_on_file ? `<p>${tE("callback_number", { phone: r.phone_on_file })}</p>` : `<p class="error">${tE("no_callback_number")}</p>`}
        <h2>${tE("record_followup")}</h2>
        ${reviewControls(r.id)}
        <div class="meta">
          <div>${tE("eidos_decision")}: <code>${esc(r.decision || "–")}</code></div>
          <div>${tE("request_id")}: <code>${esc(r.request_id || "–")}</code></div>
          <div>${tE("operation_id")}: <code>${esc(r.operation_id || "–")}</code></div>
          ${r.stream_id ? `<div>${tE("stream_id")}: <code>${esc(r.stream_id)}</code></div>` : ""}
          ${r.error_code ? `<div>${tE("error_code")}: <code>${esc(r.error_code)}</code></div>` : ""}
        </div>
      </div>
    </div>`;
  bindReview(target);
  target.scrollIntoView({ behavior: "smooth" });
}

/* ------------------------------------------------------------------ signals: risk, AI voice, child, transcript */
function riskBadge(risk, level) {
  if (risk === null || risk === undefined) return "";
  return `<span class="risk-badge ${level}" title="${tE("risk_help")}">${tE("risk_" + level)} · ${risk}</span>`;
}
function dfChip(df) {
  if (!df || !df.checked) return "";
  if (!df.verdict) return `<span class="badge grey">${tE("df_none")}</span>`;
  return df.verdict === "fake"
    ? `<span class="badge no_match">🤖 ${tE("df_fake")}${df.score !== null && df.score !== undefined ? " · " + Number(df.score).toFixed(2) : ""}</span>`
    : `<span class="badge ok">${tE("df_real")}${df.score !== null && df.score !== undefined ? " · " + Number(df.score).toFixed(2) : ""}</span>`;
}
function ageChip(age) {
  if (!age || !age.group) return "";
  if (age.group === "possible_child") return `<span class="badge warn" title="${tE("age_help")}">🧒 ${tE("age_child")} · ~${age.median_f0} Hz</span>`;
  if (age.group === "adult") return `<span class="badge grey" title="${tE("age_help")}">${tE("age_adult")} · ~${age.median_f0} Hz</span>`;
  return `<span class="badge grey" title="${tE("age_help")}">${tE("age_unclear")}</span>`;
}
const TOPIC_ICON = { money: "₹", contact_change: "☎", visit: "🚪", medical: "✚", urgent: "⏱", private_info: "🔒", deepfake: "🤖", child: "🧒" };
function topicChips(topics) {
  return Object.keys(topics || {}).map((k) => `<span class="topic t-${k}">${TOPIC_ICON[k] || ""} ${tE("tp_" + k)}</span>`).join("");
}
function highlight(text, topics) {
  let html = esc(text || "");
  const words = Object.values(topics || {}).flat().filter(Boolean).sort((a, b) => b.length - a.length);
  for (const w of words) {
    const e = esc(w).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    html = html.replace(new RegExp(/^[\x00-\x7f]+$/.test(w) ? `(?<![a-z])(${e})(?![a-z])` : `(${e})`, "gi"), "<mark>$1</mark>");
  }
  return html;
}
function transcriptBlock(tr, topics) {
  if (!tr || !tr.text) return "";
  const eng = tr.engine === "sample" ? t("tr_sample") : t("tr_engine", { engine: tr.engine || "" });
  return `<div class="transcript-box"><div class="tb-head"><b>${tE("transcript")}</b>
      <span class="hint">${esc(langName(tr.lang) || "")} · ${esc(eng)}</span></div>
    <p class="tb-text" ${tr.lang === "ur" ? 'dir="rtl"' : ""}>${highlight(tr.text, topics)}</p>
    ${Object.keys(topics || {}).length ? `<div class="chips">${topicChips(topics)}</div>` : ""}</div>`;
}
function reviewControls(id) {
  return `<div class="review-actions" data-review="${id}">
    <input placeholder="${tE("followup_note_ph")}">
    <button class="btn small" data-status="confirmed">✓ ${tE("rv_confirmed")}</button>
    <button class="btn small" data-status="escalated">↑ ${tE("rv_escalated")}</button>
    <button class="btn small danger" data-status="rejected">✕ ${tE("rv_rejected")}</button></div>`;
}
function bindReview(root) {
  $$("[data-review]", root).forEach((box) => $$("button", box).forEach((b) => b.onclick = async () => {
    await api(`/api/verifications/${box.dataset.review}/review`, { json: { status: b.dataset.status, note: $("input", box).value } });
    box.innerHTML = `<span class="badge ok">${tE("saved", { what: t("rs_" + b.dataset.status) })}</span>`;
    if (CURRENT === "history") { closeModal(); loadHistory(); }
    if (CURRENT === "queue") setTimeout(loadQueue, 700);
    updateQueueCount();
  }));
}

/* ------------------------------------------------------------------ history */
function historyTable(rows, withActions) {
  if (!rows.length) return `<p class="empty">${tE("no_checks")}</p>`;
  const rsClass = { rejected: "no_match", escalated: "review", confirmed: "ok" };
  return `<div class="table-wrap"><table><thead><tr><th>${tE("th_when")}</th><th>${tE("th_resident")}</th><th>${tE("th_contact")}</th><th>${tE("th_request")}</th><th>${tE("th_outcome")}</th><th>${tE("th_score")}</th><th>${tE("th_staff")}</th><th>${tE("th_followup")}</th></tr></thead><tbody>
    ${rows.map((v) => `<tr>
      <td>${esc(v.created_at)}</td><td>${esc(v.resident_name)}</td>
      <td>${esc(v.contact_name)} <div class="hint">${esc(v.relationship || "")}</div></td>
      <td>${esc(rtLabel(v.request_type))}<div class="hint">${esc(v.audio_source)}</div>
        <div class="chips tight" title="${esc(v.transcript || "")}">${v.deepfake_verdict === "fake" ? `<span class="topic t-deepfake">🤖</span>` : ""}${v.age_group === "possible_child" ? `<span class="topic t-child">🧒</span>` : ""}${topicChips(v.topics)}</div></td>
      <td title="${esc(reasonText(v.reason_code, v.reason))}"><span class="badge ${v.outcome}">${esc(outLabel(v.outcome, true))}</span><div class="hint">${esc(t("mode_" + v.mode))}${v.error_code ? " · " + esc(v.error_code) : ""}</div></td>
      <td>${v.similarity !== null ? Number(v.similarity).toFixed(3) : "–"}<div class="hint mono" title="${tE("request_id")}: ${esc(v.request_id || "")}">${esc((v.request_id || "").slice(0, 14))}${(v.request_id || "").length > 14 ? "…" : ""}</div></td>
      <td>${esc(v.staff_name)}</td>
      <td>${v.review_status === "pending"
          ? (withActions ? `<button class="btn small" data-followup="${v.id}">${tE("record_followup_btn")}</button>` : `<span class="badge warn">${tE("rs_pending")}</span>`)
          : `<span class="badge ${rsClass[v.review_status]}">${tE("rs_" + v.review_status)}</span><div class="hint">${esc(v.review_note || "")} ${v.reviewer_name ? "· " + esc(v.reviewer_name) : ""}</div>`}</td>
    </tr>`).join("")}</tbody></table></div>`;
}
async function loadHistory() {
  $("#historyTable").innerHTML = historyTable(await api("/api/verifications"), true);
  $$("[data-followup]").forEach((b) => b.onclick = () => {
    modal(`<h2>${tE("record_followup")}</h2><p class="hint">${tE("followup_q")}</p>${reviewControls(b.dataset.followup)}
      <div class="modal-actions"><button class="btn ghost" data-close>${tE("close")}</button></div>`);
    bindReview($("#modalBox"));
  });
}

/* ------------------------------------------------------------------ calibration */
let CAL = null;
async function loadCalibration() {
  RESIDENTS = await api("/api/residents");
  enrolledOptions($("#calContact"), "choose_claimed");
  if (ME.mode === "demo" && calInput.src === "record" && !calInput.hasAudio()) calInput.setSrc("demo");
  CAL = await api("/api/calibration");
  ME.thresholds = CAL.thresholds;
  renderCalChart(); renderCalZone(); renderCalTable();
}
$("#calForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!$("#calContact").value) return alertBox(t("need_contact"));
  if (!calInput.hasAudio()) return alertBox(t("need_audio"));
  const fd = new FormData();
  fd.append("contact_id", $("#calContact").value);
  fd.append("label", $("#calForm input[name=label]:checked").value);
  calInput.appendTo(fd);
  const btn = $("#calBtn"); btn.disabled = true; btn.textContent = t("cal_running");
  try { await api("/api/calibration", { method: "POST", body: fd }); }
  catch (err) { alertBox(err.message); }
  finally { btn.disabled = false; btn.textContent = t("cal_add"); }
  const keepContact = $("#calContact").value;
  await loadCalibration();
  $("#calContact").value = keepContact;
});

function renderCalChart() {
  const W = 560, H = 240, L = 128, R = 14, T = 34, B = 44, iw = W - L - R;
  const x = (v) => L + (pct(v) / 100) * iw;
  const rows = { same: 95, different: 160 };
  const th = CAL.thresholds, sg = CAL.suggestion;
  const lo = th.borderline_no_match_above, hi = th.weak_match_below;
  let svg = `<svg class="cal-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${tE("cal_chart_title")}">`;
  // zones (current thresholds)
  svg += `<rect x="${L}" y="${T}" width="${x(lo) - L}" height="${H - T - B}" fill="#fde8e8"/>`;
  svg += `<rect x="${x(lo)}" y="${T}" width="${x(hi) - x(lo)}" height="${H - T - B}" fill="#fff1d6"/>`;
  svg += `<rect x="${x(hi)}" y="${T}" width="${L + iw - x(hi)}" height="${H - T - B}" fill="#e3f5ea"/>`;
  const zl = (a, b, key, color) => `<text x="${(x(a) + x(b)) / 2}" y="${T - 10}" text-anchor="middle" font-size="13" font-weight="700" style="fill:${color}">${tE(key)}</text>`;
  svg += zl(SCALE.min, lo, "cal_zone_nomatch", "#c0262d") + zl(lo, hi, "cal_zone_review", "#9a5a00") + zl(hi, SCALE.max, "cal_zone_match", "#157a45");
  // axis ticks
  for (let v = -0.2; v <= 1.0001; v += 0.2) {
    const xv = x(v);
    svg += `<line x1="${xv}" x2="${xv}" y1="${H - B}" y2="${H - B + 5}" stroke="#b9b5cc"/><text x="${xv}" y="${H - B + 19}" text-anchor="middle" font-size="13">${v.toFixed(1)}</text>`;
  }
  svg += `<line x1="${L}" x2="${L + iw}" y1="${H - B}" y2="${H - B}" stroke="#b9b5cc"/>`;
  svg += `<text x="${L + iw / 2}" y="${H - 4}" text-anchor="middle" font-size="13">${tE("cal_axis")}</text>`;
  // suggested thresholds as dashed lines
  if (sg.ready) for (const v of [sg.borderline_no_match_above, sg.weak_match_below])
    svg += `<line x1="${x(v)}" x2="${x(v)}" y1="${T}" y2="${H - B}" stroke="#1b1838" stroke-width="2" stroke-dasharray="5 4"/>`;
  // row labels (direct labels)
  svg += `<text x="${L - 12}" y="${rows.same + 4}" text-anchor="end" font-size="13" font-weight="600" style="fill:#1b1838">${tE("cal_same_legend")}</text>`;
  svg += `<text x="${L - 12}" y="${rows.different + 4}" text-anchor="end" font-size="13" font-weight="600" style="fill:#1b1838">${tE("cal_diff_legend")}</text>`;
  // points: circles for same person, diamonds for different person (shape + colour)
  const placed = [];
  CAL.samples.filter((s) => s.similarity !== null).forEach((s) => {
    const cx = x(s.similarity); let cy = rows[s.label];
    const near = placed.filter((p) => p.label === s.label && Math.abs(p.cx - cx) < 12).length;
    cy += (near % 2 ? 1 : -1) * Math.ceil(near / 2) * 13;
    placed.push({ label: s.label, cx });
    const tip = esc(t("cal_score_tip", { who: t(s.label === "same" ? "cal_same_legend" : "cal_diff_legend"), score: s.similarity.toFixed(3), contact: s.contact_name }));
    svg += s.label === "same"
      ? `<circle class="dot" data-tip="${tip}" cx="${cx}" cy="${cy}" r="7" fill="var(--s-same)" stroke="#fff" stroke-width="2"/>`
      : `<rect class="dot" data-tip="${tip}" x="${cx - 6.5}" y="${cy - 6.5}" width="13" height="13" transform="rotate(45 ${cx} ${cy})" fill="var(--s-diff)" stroke="#fff" stroke-width="2"/>`;
  });
  svg += `</svg>`;
  $("#calChart").innerHTML = `<div class="cal-legend"><span><svg width="14" height="14"><circle cx="7" cy="7" r="6" fill="var(--s-same)"/></svg>${tE("cal_same_legend")}</span>
    <span><svg width="14" height="14"><rect x="2.5" y="2.5" width="9" height="9" transform="rotate(45 7 7)" fill="var(--s-diff)"/></svg>${tE("cal_diff_legend")}</span></div>` + svg;
  $$("#calChart .dot").forEach((d) => {
    d.addEventListener("mousemove", (e) => { const tt = $("#tooltip"); tt.textContent = d.dataset.tip.replace(/&amp;/g, "&"); tt.style.left = e.clientX + 12 + "px"; tt.style.top = e.clientY + 12 + "px"; tt.classList.remove("hidden"); });
    d.addEventListener("mouseleave", () => $("#tooltip").classList.add("hidden"));
  });
}
function renderCalZone() {
  const th = CAL.thresholds, sg = CAL.suggestion;
  let html = `<div class="zone-box"><div><div class="hint">${tE("cal_current")}</div><div class="big">${th.borderline_no_match_above.toFixed(2)} – ${th.weak_match_below.toFixed(2)}</div></div>`;
  html += sg.ready
    ? `<div><div class="hint">${tE("cal_suggested")}</div><div class="big">${sg.borderline_no_match_above.toFixed(2)} – ${sg.weak_match_below.toFixed(2)}</div></div></div>
       <p class="zone-note">${tE(sg.overlap ? "cal_overlap" : "cal_gap")}</p>`
    : `<div><div class="hint">${tE("cal_suggested")}</div><div class="big">–</div></div></div>
       <p class="zone-note">${tE("cal_need", { s: sg.need_same, d: sg.need_different })}</p>`;
  html += `<p class="hint">${tE("cal_zone_text", { low: th.borderline_no_match_above.toFixed(2), high: th.weak_match_below.toFixed(2) })}</p>
    <div class="btn-row">
      ${sg.ready ? `<button class="btn primary" id="calApply">${tE("cal_apply")}</button>` : ""}
      <button class="btn" id="calReset">${tE("cal_reset")}</button>
      <button class="btn ghost danger" id="calClear">${tE("cal_clear")}</button>
    </div>
    <form class="manual" id="calManual">
      <label>${tE("cal_low")}<input type="number" step="0.01" min="-1" max="1" name="low" value="${th.borderline_no_match_above}"></label>
      <label>${tE("cal_high")}<input type="number" step="0.01" min="-1" max="1" name="high" value="${th.weak_match_below}"></label>
      <button class="btn">${tE("cal_save_manual")}</button>
    </form>`;
  $("#calZone").innerHTML = html;
  const after = async (p) => { try { await p; alertBox(t("cal_applied")); } catch (err) { alertBox(err.message); } loadCalibration(); };
  if (sg.ready) $("#calApply").onclick = () => after(api("/api/calibration/apply", { json: { weak_match_below: sg.weak_match_below, borderline_no_match_above: sg.borderline_no_match_above } }));
  $("#calReset").onclick = () => after(api("/api/calibration/apply", { json: { reset: true } }));
  $("#calClear").onclick = async () => { await api("/api/calibration", { method: "DELETE" }); loadCalibration(); };
  $("#calManual").onsubmit = (e) => { e.preventDefault(); const f = new FormData(e.target); after(api("/api/calibration/apply", { json: { weak_match_below: f.get("high"), borderline_no_match_above: f.get("low") } })); };
}
function renderCalTable() {
  const rows = CAL.samples;
  $("#calTable").innerHTML = rows.length ? `<div class="table-wrap"><table><thead><tr><th>${tE("th_when")}</th><th>${tE("th_contact")}</th><th>${tE("th_label")}</th><th>${tE("th_score")}</th><th>${tE("eidos_decision")}</th></tr></thead><tbody>
    ${rows.slice().reverse().map((s) => `<tr><td>${esc(s.created_at)}</td><td>${esc(s.contact_name)}<div class="hint">${esc(s.audio_source)}</div></td>
      <td>${tE(s.label === "same" ? "cal_same_legend" : "cal_diff_legend")}</td>
      <td>${s.similarity !== null ? s.similarity.toFixed(3) : "–"}</td><td>${esc(s.decision || s.error_code || "–")}</td></tr>`).join("")}
    </tbody></table></div>` : `<p class="empty">${tE("cal_none")}</p>`;
}

/* ------------------------------------------------------------------ live call */
/* The browser sends 16 kHz PCM to OUR backend over a WebSocket. The backend relays it to the
   Eidos live-call stream with the API key, and sends the results back here as they arrive. */
let LIVE = null;
function confirmLeaveLive() {
  if (!LIVE || LIVE.phase === "done") return true;
  if (!window.confirm(t("live_leave_q"))) return false;
  LIVE.stop(); return true;
}
async function loadLive() {
  RESIDENTS = await api("/api/residents");
  enrolledOptions($("#liveContact"), "choose_claimed");
  const sel = $("#liveClip"), prev = sel.value;
  const clips = CLIPS.filter((c) => c.use === "live").concat(CLIPS.filter((c) => c.use === "verify"));
  sel.innerHTML = clips.map((c) => `<option value="${esc(c.file)}">${esc(c.title)} · ${c.seconds}s</option>`).join("");
  if (prev) sel.value = prev;
  if (ME.mode === "demo" && !LIVE && !loadLive.touched) $("#liveForm input[value=clip]").checked = true;
  renderLiveSrc(); renderCaps();
  if (!LIVE) renderLiveIdle();
}
function renderLiveSrc() {
  const src = $("#liveForm input[name=src]:checked").value;
  $("#liveClip").classList.toggle("hidden", src !== "clip");
  $("#liveFile").classList.toggle("hidden", src !== "file");
  $("#liveSrcHint").textContent = src === "clip" ? t("live_clip_hint") : src === "file" ? t("live_file_hint") : t("live_mic_hint") + " " + t("df_tip");
}
$("#liveFile").addEventListener("change", () => { loadLive.touched = true; });
$$("#liveForm input[name=src]").forEach((r) => r.addEventListener("change", () => { loadLive.touched = true; renderLiveSrc(); }));
function renderCaps() {
  const tr = ME.transcription || {}, lc = ME.live_calls || {};
  const trText = tr.engine ? t("cap_tr_on", { engine: tr.engine }) + (tr.status === "loading" ? " " + t("cap_tr_loading") : tr.status === "error" ? " " + t("cap_tr_error") : "")
    : t(tr.status === "off" ? "cap_tr_off" : "cap_tr_missing");
  $("#liveCaps").innerHTML = [
    `<span class="cap ${lc.ready ? "on" : "off"}">${tE(lc.ready ? "cap_stream" : "cap_stream_missing")}</span>`,
    `<span class="cap ${ME.deepfake ? "on" : "off"}">${tE(ME.deepfake ? "cap_df_on" : "cap_df_off")}</span>`,
    `<span class="cap ${tr.engine ? "on" : "off"}">${esc(trText)}</span>`,
    `<span class="cap on">${tE("cap_age")}</span>`].join("");
}
function renderLiveIdle() {
  $("#livePanel").innerHTML = `<div class="live-idle">
      <div class="wave small" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i><i></i><i></i></div>
      <h2>${tE("live_idle_title")}</h2>
      <ol class="steps-list"><li>${tE("live_idle_1")}</li><li>${tE("live_idle_2")}</li><li>${tE("live_idle_3")}</li></ol>
    </div>`;
}
$("#liveForm").addEventListener("submit", (e) => {
  e.preventDefault();
  if (LIVE && LIVE.phase !== "done") return LIVE.stop();
  if (!$("#liveContact").value) return alertBox(t("need_contact"));
  const src = $("#liveForm input[name=src]:checked").value;
  const clip = src === "clip" ? $("#liveClip").value : null;
  const file = src === "file" ? $("#liveFile").files[0] : null;
  if (src === "file" && !file) return alertBox(t("live_need_file"));
  $("#liveResult").innerHTML = "";
  LIVE = new LiveCall({ contactId: $("#liveContact").value, requestType: $("#liveRequest").value,
    callerLang: $("#liveLang").value, clip, file });
  LIVE.start();
});

class LiveCall {
  constructor(o) {
    this.o = o; this.phase = "connecting"; this.seconds = 0; this.speech = 0;
    this.verification = null; this.deepfake = []; this.age = null; this.pieces = []; this.topics = {};
    this.error = null; this.info = {};
    // Create the audio context inside the click, so the browser allows sound to play.
    this.ctx = new (window.AudioContext || window.webkitAudioContext)();
  }
  async start() {
    this.renderShell(); this.setButton();
    const q = new URLSearchParams({ contact_id: this.o.contactId, request_type: this.o.requestType, caller_lang: this.o.callerLang || "" });
    if (this.o.clip) q.set("demo_clip", this.o.clip);
    this.ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/call?${q}`);
    this.ws.binaryType = "arraybuffer";
    this.ws.onmessage = (e) => { try { this.onMsg(JSON.parse(e.data)); } catch (err) { console.error(err); } };
    this.ws.onclose = () => this.onClose();
    this.ws.onerror = () => { if (this.phase === "connecting") this.fail("stream_failed", t("live_ws_failed")); };
  }
  async startAudio() {
    try {
      const ctx = this.ctx;
      if (ctx.state === "suspended") await ctx.resume();
      await ctx.audioWorklet.addModule("/static/pcm-worklet.js");
      this.node = new AudioWorkletNode(ctx, "pcm16k");
      this.node.port.onmessage = (e) => { if (this.ws.readyState === 1 && this.phase === "listening") this.ws.send(e.data); };
      const mute = ctx.createGain(); mute.gain.value = 0; this.node.connect(mute).connect(ctx.destination);
      this.analyser = ctx.createAnalyser(); this.analyser.fftSize = 1024;
      if (this.o.clip || this.o.file) {
        // A demo clip or an uploaded recording is streamed exactly as recorded (no speaker or microphone in between).
        const bytes = this.o.file ? await this.o.file.arrayBuffer() : await (await fetch("/demo_clips/" + encodeURIComponent(this.o.clip))).arrayBuffer();
        const buf = await ctx.decodeAudioData(bytes);
        this.src = ctx.createBufferSource(); this.src.buffer = buf;
        this.src.connect(ctx.destination);       // staff hear the "caller"
        this.src.onended = () => { if (this.phase === "listening") setTimeout(() => this.stop(), 600); };
        this.src.start();
      } else {
        // Browser "clean-up" filters reshape the voice and can hide the traces of an AI voice, so they are off for the live check.
        this.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false, channelCount: 1 } });
        this.src = ctx.createMediaStreamSource(this.stream);
      }
      this.src.connect(this.node); this.src.connect(this.analyser);
      this.phase = "listening"; this.t0 = performance.now(); this.setButton(); this.update(); this.draw();
      this.tick = setInterval(() => { this.renderTimer(); }, 250);
    } catch (err) {
      this.fail("mic", err && err.name === "NotAllowedError" ? t("mic_blocked") : String(err.message || err));
      try { this.ws.close(); } catch (_) { /* already closed */ }
    }
  }
  stop() {
    if (this.phase !== "listening" && this.phase !== "connecting") return;
    this.phase = "ending"; this.setButton(); this.update();
    try { if (this.ws.readyState === 1) this.ws.send(JSON.stringify({ type: "stop" })); } catch (_) { /* gone */ }
    this.stopAudio();
  }
  stopAudio() {
    clearInterval(this.tick);
    try { if (this.src && this.src.stop) this.src.stop(); } catch (_) { /* not started */ }
    if (this.stream) this.stream.getTracks().forEach((tr) => tr.stop());
    if (this.ctx.state !== "closed") this.ctx.close().catch(() => { /* already closed */ });
  }
  fail(code, message) {
    this.error = { code, message }; this.phase = "done"; this.stopAudio(); this.setButton(); this.update();
  }
  onClose() {
    if (this.phase !== "done") {
      if (!this.final && !this.error) this.error = { code: "stream_failed", message: t("live_ws_closed") };
      this.phase = "done"; this.stopAudio(); this.setButton(); this.update();
    }
  }
  onMsg(m) {
    switch (m.ev) {
      case "ready": this.info = m; this.startAudio(); break;
      case "stream_ready": this.info.stream_id = m.stream_id; this.info.simulated = m.simulated; break;
      case "level": this.seconds = m.seconds; this.speech = m.speech_seconds; this.renderSpeech(); return;
      case "verification": this.verification = m; break;
      case "deepfake": this.deepfake.push(m); break;
      case "age": this.age = m; break;
      case "transcript": this.pieces.push(m); this.topics = m.topics || {}; this.info.transcript = m.engine; break;
      case "ending": this.phase = "ending"; this.setButton(); break;
      case "error":
        if (m.fatal) { this.fail(m.code, errText(m.code, m.message)); return; }
        this.error = { code: m.code, message: errText(m.code, m.message) }; break;
      case "final":
        this.final = m; this.phase = "done"; this.stopAudio(); this.setButton(); this.update();
        try { this.ws.close(1000); } catch (_) { /* closed */ }
        renderResult(m, $("#liveResult")); updateQueueCount(); return;
    }
    this.update();
  }
  setButton() {
    const b = $("#liveStart"), lab = $("span:last-child", b);
    b.classList.toggle("danger-solid", this.phase === "listening" || this.phase === "connecting");
    b.classList.toggle("recording", this.phase === "listening");
    b.disabled = this.phase === "ending";
    lab.textContent = t(this.phase === "listening" || this.phase === "connecting" ? "live_end" : this.phase === "ending" ? "live_finishing" : "live_start");
    $$("#liveForm select, #liveForm input").forEach((el) => { el.disabled = this.phase !== "done"; });
  }
  /* ---- rendering */
  renderShell() {
    $("#livePanel").innerHTML = `
      <div class="live-head"><span class="live-dot"></span><b class="lv-phase"></b>
        <span class="lv-timer mono">0:00</span><span class="lv-mode"></span></div>
      <canvas class="lv-wave" height="64" aria-hidden="true"></canvas>
      <div class="speech-track" title="${tE("speech_track_help")}"><div class="fill"></div>
        <span class="mk" style="left:20%"><i></i>${tE("mk_first")}</span><span class="mk end"><i></i>${tE("mk_latest")}</span></div>
      <div class="lv-speech hint"></div>
      <div class="live-tiles"><div class="tile" id="lvVerify"></div><div class="tile" id="lvDeepfake"></div><div class="tile" id="lvAge"></div></div>
      <div class="transcript-box live"><div class="tb-head"><b>${tE("live_transcript")}</b><span class="hint lv-tr-engine"></span></div>
        <div class="tb-text lv-transcript"></div><div class="chips lv-topics"></div></div>
      <div class="lv-error"></div>`;
    this.update();
  }
  renderTimer() {
    if (!this.t0) return;
    const s = Math.floor((performance.now() - this.t0) / 1000);
    $(".lv-timer").textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  }
  renderSpeech() {
    const p = $("#livePanel"); if (!$(".speech-track", p)) return;
    $(".speech-track .fill", p).style.width = Math.min(100, (this.speech / 15) * 100) + "%";
    $(".lv-speech", p).textContent = t("speech_so_far", { s: this.speech.toFixed(1) });
  }
  update() {
    const p = $("#livePanel"); if (!$(".live-head", p)) return;
    const phaseKey = { connecting: "ph_connecting", listening: "ph_listening", ending: "ph_ending", done: "ph_done" }[this.phase];
    $(".lv-phase", p).textContent = t(phaseKey);
    $(".live-head", p).className = "live-head " + this.phase;
    $(".lv-mode", p).innerHTML = this.info.mode ? `<span class="badge ${this.info.mode}">${tE(this.info.mode === "demo" ? "simulated" : "live")}</span>` : "";
    this.renderSpeech();
    $("#lvVerify").innerHTML = this.verifyTile();
    $("#lvDeepfake").innerHTML = this.deepfakeTile();
    $("#lvAge").innerHTML = this.ageTile();
    const tr = $(".lv-transcript", p);
    const eng = this.info.transcript;
    $(".lv-tr-engine", p).textContent = eng === "sample" ? t("tr_sample") : eng ? t("tr_engine", { engine: eng }) : t("tr_none");
    tr.innerHTML = this.pieces.length ? this.pieces.map((x) => `<span class="piece"><span class="ts mono">${fmtS(x.start)}</span> ${highlight(x.text, this.topics)}</span>`).join(" ")
      : `<span class="hint">${tE(eng ? "tr_waiting" : "tr_off_hint")}</span>`;
    tr.scrollTop = tr.scrollHeight;
    $(".lv-topics", p).innerHTML = topicChips(this.topics);
    $(".lv-error", p).innerHTML = this.error ? `<div class="alert"><span class="ico">⚠️</span><div><b>${esc(this.error.message)}</b>${this.error.code ? ` <code class="mono">${esc(this.error.code)}</code>` : ""}</div></div>` : "";
  }
  liveOutcome() {
    const v = this.verification;
    const fake = this.deepfake.some((d) => d.verdict === "fake");
    if (fake) return { outcome: "no_match", reason: "deepfake_suspected" };
    if (!v) return null;
    return { outcome: v.outcome, reason: v.reason_code };
  }
  verifyTile() {
    const v = this.verification, o = this.liveOutcome();
    const head = `<div class="tile-label">${tE("tile_verify")}</div>`;
    if (!o) {
      const waiting = this.phase === "listening" || this.phase === "connecting";
      return head + `<div class="tile-main waiting"><span class="spinner"></span>${tE(waiting ? (this.speech < 3 ? "tv_need3" : "tv_reading") : this.phase === "ending" ? "tv_final" : "tv_none")}</div>
        <div class="hint">${tE("tv_help")}</div>`;
    }
    const dfPending = ME.deepfake && o.outcome === "match" && !this.deepfake.length && this.phase !== "done";
    const cls = dfPending ? "review" : o.outcome;
    return head + `<div class="tile-main ${cls}"><span class="icon">${OUTCOME_ICON[cls]}</span>${esc(dfPending ? t("tv_match_wait_df") : t("out_" + o.outcome))}</div>
      ${v && v.similarity !== null && v.similarity !== undefined ? `<div class="hint">${tE("similarity_label")}: <b>${Number(v.similarity).toFixed(3)}</b></div>` : ""}
      <div class="hint">${v ? tE(v.early ? "tv_early" : "tv_decided", { s: Number(v.speech_seconds || this.speech).toFixed(1) }) : ""}</div>${o.reason === "deepfake_suspected" ? `<div class="hint df-override">${tE("tv_df_override")}</div>` : ""}`;
  }
  deepfakeTile() {
    const head = `<div class="tile-label">${tE("tile_df")}</div>`;
    if (!ME.deepfake) return head + `<div class="tile-main grey">${tE("df_off")}</div>`;
    const last = this.deepfake[this.deepfake.length - 1];
    if (!last) return head + `<div class="tile-main waiting"><span class="spinner"></span>${tE(this.phase === "done" ? "df_none" : "df_waiting")}</div><div class="hint">${tE("df_help")}</div>`;
    const fake = last.verdict === "fake";
    const pts = this.deepfake.map((d) => d.score);
    const spark = pts.length > 1 ? `<svg class="spark" viewBox="0 0 100 24" preserveAspectRatio="none" aria-hidden="true"><polyline fill="none" stroke="currentColor" stroke-width="2" points="${pts.map((s, i) => `${(i / (pts.length - 1)) * 100},${24 - s * 22}`).join(" ")}"/></svg>` : "";
    return head + `<div class="tile-main ${fake ? "no_match" : "match"}"><span class="icon">${fake ? "🤖" : "✓"}</span>${tE(fake ? "df_fake" : "df_real")}</div>
      <div class="hint">${tE("df_score", { s: Number(last.score).toFixed(2) })} · ${tE(last.early ? "df_early" : "df_update", { n: this.deepfake.length, s: Number(last.speech_seconds || 0).toFixed(0) })}</div>${spark}`;
  }
  ageTile() {
    const head = `<div class="tile-label">${tE("tile_age")}</div>`;
    const a = this.age;
    if (!a || a.group === "unclear") return head + `<div class="tile-main waiting"><span class="spinner"></span>${tE(this.phase === "done" ? "age_unclear" : "age_listening")}</div><div class="hint">${tE("age_help")}</div>`;
    const child = a.group === "possible_child";
    return head + `<div class="tile-main ${child ? "review" : "grey"}"><span class="icon">${child ? "🧒" : "👤"}</span>${tE(child ? "age_child" : "age_adult")}</div>
      <div class="hint">${tE("age_pitch", { hz: a.median_f0 })} · ${tE("age_rough")}</div>`;
  }
  draw() {
    const cv = $("#livePanel .lv-wave"); if (!cv || !this.analyser || this.phase === "done") return;
    const w = cv.width = cv.clientWidth * (window.devicePixelRatio || 1), h = cv.height = 64 * (window.devicePixelRatio || 1);
    const g = cv.getContext("2d"), data = new Uint8Array(this.analyser.fftSize);
    this.analyser.getByteTimeDomainData(data);
    this.levels = this.levels || [];
    let peak = 0; for (const x of data) peak = Math.max(peak, Math.abs(x - 128) / 128);
    this.levels.push(peak); if (this.levels.length > 120) this.levels.shift();
    g.clearRect(0, 0, w, h);
    const bw = w / 120;
    const css = getComputedStyle(document.documentElement);
    g.fillStyle = this.phase === "listening" ? css.getPropertyValue("--primary") : css.getPropertyValue("--muted");
    this.levels.forEach((l, i) => { const bh = Math.max(2, l * h * 1.6); g.fillRect(i * bw + bw * 0.2, (h - Math.min(h, bh)) / 2, bw * 0.6, Math.min(h, bh)); });
    requestAnimationFrame(() => this.draw());
  }
}
const fmtS = (s) => { s = Math.round(s || 0); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
function errText(code, fallback) {
  if (code && I18N.en["reason_err_" + code]) return t("reason_err_" + code);
  if (code && I18N.en["e_" + code]) return t("e_" + code);
  return fallback || t("reason_err_other");
}

/* ------------------------------------------------------------------ review queue */
let QUEUE = { items: [], counts: {} }, QFILTER = null;
async function updateQueueCount() {
  try {
    const d = await api("/api/review-queue");
    QUEUE = d;
    const n = d.items.length, b = $("#queueCount");
    b.textContent = n; b.classList.toggle("hidden", !n);
  } catch (_) { /* signed out */ }
}
async function loadQueue() {
  QUEUE = await api("/api/review-queue");
  const sort = $("#queueSort"), prev = sort.value || "risk";
  sort.innerHTML = ["risk", "new", "contact"].map((k) => `<option value="${k}">${tE("sort_" + k)}</option>`).join("");
  sort.value = prev;
  renderQueue();
}
$("#queueSearch").addEventListener("input", () => renderQueue());
$("#queueSort").addEventListener("change", () => renderQueue());
function renderQueue() {
  const c = QUEUE.counts || {};
  const keys = Object.keys(TOPIC_ICON).filter((k) => c[k]);
  $("#queueChips").innerHTML = `<button class="chip ${QFILTER ? "" : "on"}" data-f="">${tE("filter_all")} · ${QUEUE.items.length}</button>`
    + keys.map((k) => `<button class="chip ${QFILTER === k ? "on" : ""}" data-f="${k}">${TOPIC_ICON[k]} ${tE("tp_" + k)} · ${c[k]}</button>`).join("");
  $$("#queueChips .chip").forEach((b) => b.onclick = () => { QFILTER = b.dataset.f || null; renderQueue(); });
  const q = $("#queueSearch").value.trim().toLowerCase();
  let items = QUEUE.items.filter((v) => {
    if (QFILTER === "deepfake" && v.deepfake_verdict !== "fake") return false;
    if (QFILTER === "child" && v.age_group !== "possible_child") return false;
    if (QFILTER && !["deepfake", "child"].includes(QFILTER) && !(v.topics || {})[QFILTER]) return false;
    if (q && ![v.transcript, v.contact_name, v.resident_name, v.relationship].some((x) => (x || "").toLowerCase().includes(q))) return false;
    return true;
  });
  const by = $("#queueSort").value;
  items.sort(by === "new" ? (a, b) => b.id - a.id : by === "contact" ? (a, b) => (a.contact_name || "").localeCompare(b.contact_name || "") || b.risk - a.risk : (a, b) => b.risk - a.risk || b.id - a.id);
  $("#queueList").innerHTML = items.length ? items.map(queueItem).join("") : `<div class="card empty">${tE(QUEUE.items.length ? "queue_no_match" : "queue_empty")}</div>`;
  bindReview($("#queueList"));
}
function queueItem(v) {
  const tr = v.transcript ? `<p class="q-transcript" ${v.transcript_lang === "ur" ? 'dir="rtl"' : ""}>“${highlight(v.transcript.length > 320 ? v.transcript.slice(0, 320) + "…" : v.transcript, v.topics)}”</p>`
    : `<p class="hint">${tE("q_no_transcript")}</p>`;
  const flags = [v.deepfake_verdict === "fake" ? `<span class="topic t-deepfake">🤖 ${tE("df_fake")}</span>` : "",
    v.age_group === "possible_child" ? `<span class="topic t-child">🧒 ${tE("age_child")}</span>` : "", topicChips(v.topics)].join("");
  return `<div class="card q-item ${v.risk_level}">
    <div class="q-risk"><div class="n">${v.risk}</div><div class="l">${tE("risk_" + v.risk_level)}</div></div>
    <div class="q-main">
      <div class="q-top"><span class="badge ${v.outcome}">${esc(outLabel(v.outcome, true))}</span>
        <b>${esc(v.contact_name)}</b> <span class="muted">(${esc(v.relationship || t("contact_word"))} · ${esc(v.resident_name)})</span>
        <span class="hint">· ${esc(rtLabel(v.request_type))} · ${esc(v.created_at)} · ${tE(v.channel === "live" ? "ch_live" : "ch_recording")}</span></div>
      <div class="q-reason hint">${esc(reasonText(v.reason_code, v.reason))}${v.similarity !== null ? ` · ${tE("similarity_label")} ${Number(v.similarity).toFixed(2)}` : ""}</div>
      ${flags ? `<div class="chips">${flags}</div>` : ""}
      ${tr}
      <div class="hint">${v.phone_on_file ? tE("callback_number", { phone: v.phone_on_file }) : tE("no_callback_number")}</div>
      ${reviewControls(v.id)}
    </div></div>`;
}

/* ------------------------------------------------------------------ modal */
function modal(html) {
  $("#modalBox").innerHTML = html; $("#modal").classList.remove("hidden");
  $$("[data-close]", $("#modalBox")).forEach((b) => b.onclick = closeModal);
}
function closeModal() { $("#modal").classList.add("hidden"); $("#modalBox").innerHTML = ""; }
function alertBox(msg) { modal(`<p>${esc(msg)}</p><div class="modal-actions"><button class="btn primary" data-close>${tE("ok")}</button></div>`); }
$("#modal").addEventListener("click", (e) => { if (e.target.id === "modal") closeModal(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeModal(); });

mountPrefs();
applyStaticText();
boot();
