// Wisal console: dashboard with a tappable region map, lines, line profile, live call. Vanilla JS, no build step.
// Pages render their frame once and then update in place, so polling never resets a hover, a scroll or a selection.
"use strict";

const $app = document.getElementById("app");
let META = null, MAP = null;
let timers = [];
let liveRoom = null;

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (a, b) => (b ? Math.round((100 * a) / b) + "%" : "–");
const day = (iso) => (iso ? new Date(iso + (iso.length === 10 ? "T00:00:00" : "")).toLocaleDateString("en-GB", { day: "numeric", month: "short" }) : "–");
const $ = (id) => document.getElementById(id);

async function api(path, opts = {}) {
  const res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail || res.statusText);
  return body;
}
function every(ms, fn) { fn(); timers.push(setInterval(fn, ms)); }
function stopTimers() { timers.forEach(clearInterval); timers = []; }

// Hash routing with query: #/lines?status=due&region=makkah
function parseHash() {
  const [path, query] = location.hash.replace(/^#\/?/, "").split("?");
  return { parts: path.split("/").filter(Boolean), q: Object.fromEntries(new URLSearchParams(query || "")) };
}
function go(path, q = {}) {
  const qs = new URLSearchParams(Object.entries(q).filter(([, v]) => v !== undefined && v !== null && v !== "")).toString();
  location.hash = "#/" + path + (qs ? "?" + qs : "");
}
function setQuery(q) { // change the query without a full re-route
  const { parts } = parseHash();
  history.replaceState(null, "", "#/" + parts.join("/") + (Object.keys(q).length ? "?" + new URLSearchParams(q) : ""));
}

const label = {
  aspect: (k) => META.aspects[k]?.en || k,
  want: (k) => META.wants[k]?.en || k,
  reason: (k) => META.quiet_reasons[k]?.en || k,
  lang: (k) => META.languages[k]?.name || k,
  country: (k) => META.countries[k]?.name || k,
  kind: (k) => META.call_kinds[k]?.en || k,
  region: (k) => META.regions[k]?.en || k,
  bundle: (id) => META.bundles.find((b) => b.id === id)?.name || META.actions.find((a) => a.id === id)?.name || id || "–",
  action: (k) => META.action_types[k]?.en || k,
  decision: (k) => META.decisions[k]?.en || k,
  creason: (k) => META.contact_reasons[k]?.en || k,
};
const BADGE = { call: "call", dont_call: "dont", route_to_care: "care" };
const badge = (d) => `<span class="badge ${BADGE[d.decision]}" title="${esc(d.reason)}">${esc(label.decision(d.decision))}</span>`;
const ar = (txt) => (txt ? ` <span class="arsub">${esc(txt)}</span>` : "");
const STATUS = { due: ["Due soon", "warn"], missed: ["Missed", "bad"], lapsed: ["Lapsed", "bad"], ok: ["On rhythm", "good"], unknown: ["–", "muted"] };
const RESPONSE = { accepted: ["Accepted", "good"], declined: ["Declined", "bad"], thinking: ["Will think", "warn"], not_offered: ["Not offered", "muted"] };

function bars(rows, total, onClickAttr) {
  const max = Math.max(1, ...rows.map((r) => r.n));
  if (!rows.length) return `<p class="muted">Nothing recorded yet.</p>`;
  return `<div class="bars">${rows.map((r) => `<div class="row" title="${esc(r.label)}: ${r.n} of ${total}">
    <div>${esc(r.label)}</div><div class="track"><div class="fill" style="width:${(100 * r.n) / max}%"></div></div>
    <div class="v">${r.n} · ${pct(r.n, total)}</div></div>`).join("")}</div>`;
}

// ------------------------------------------------------------------------------------------------ the map
// One hue, light to dark (magnitude). Regions without enough calls for a rate are grey and hatched, and say so.
const RAMP = ["#cce3fd", "#84b9f3", "#338ced", "#2370cd", "#0f4a96"];
const METRICS = {
  missed: { name: "Missed a recharge", get: (r) => r.missed_share, fmt: (v) => Math.round(100 * v) + "%",
            basis: (r) => `${r.missed} of ${r.lines} lines are late or lapsed` },
  extra: { name: "Spent outside the bundle", get: (r) => r.extra_avg, fmt: (v) => Math.round(v) + " SAR",
           basis: () => "average per line per month, on top of the bundle" },
  accept: { name: "Suggestions accepted", get: (r) => r.accept_rate, fmt: (v) => Math.round(100 * v) + "%",
            basis: (r) => `${r.accepted} of ${r.offered} suggestions` },
  coverage: { name: "Coverage complaints", get: (r) => r.coverage_share, fmt: (v) => Math.round(100 * v) + "%",
              basis: (r) => `share of ${r.calls} calls that disliked coverage` },
};

// Quantile steps: each shade holds about the same number of regions, so one outlier cannot wash out the rest.
function steps(values) {
  const v = [...values].sort((a, b) => a - b);
  const cuts = RAMP.map((_, i) => v[Math.min(v.length - 1, Math.floor(((i + 1) * v.length) / RAMP.length))]);
  cuts[RAMP.length - 1] = v[v.length - 1];
  return { lo: v[0], cuts, index: (x) => Math.max(0, cuts.findIndex((c) => x <= c)) };
}

function mapFrame() {
  return `<div class="mapwrap"><svg id="map" viewBox="${MAP.viewBox}" role="img" aria-label="Map of Saudi Arabia by region">
      <defs><pattern id="hatch" width="2" height="2" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
        <rect width="2" height="2" fill="#eee"/><line x1="0" y1="0" x2="0" y2="2" stroke="#ccc" stroke-width="0.8"/></pattern></defs>
      ${MAP.regions.map((r) => `<path class="region" data-r="${r.key}" d="${r.d}" tabindex="0"><title>${esc(r.en)}</title></path>`).join("")}
      <g id="maplabels"></g></svg>
    <div class="tip" id="tip" hidden></div></div>
    <div class="legend" id="legend"></div>
    <p class="attr">Tap a region to filter the whole dashboard. Map © OpenStreetMap contributors, geoBoundaries (ODbL).</p>`;
}

function paintMap(d, metricKey, selected) {
  const m = METRICS[metricKey];
  const vals = Object.values(d.regions).map(m.get).filter((v) => v !== null && v !== undefined);
  const s = steps(vals.length ? vals : [0]);
  document.querySelectorAll("#map .region").forEach((p) => {
    const r = d.regions[p.dataset.r];
    const v = r ? m.get(r) : null;
    p.setAttribute("fill", v === null || v === undefined ? "url(#hatch)" : RAMP[s.index(v)]);
    p.classList.toggle("sel", p.dataset.r === selected);
    p.classList.toggle("dim", !!selected && p.dataset.r !== selected);
  });
  const sel = MAP.regions.find((r) => r.key === selected);
  $("maplabels").innerHTML = sel ? `<text x="${sel.cx}" y="${sel.cy}" class="maplabel">${esc(sel.en)}</text>` : "";
  $("legend").innerHTML = `<span class="muted">${esc(m.name)}</span>` + RAMP.map((c, i) =>
    `<span class="key"><i style="background:${c}"></i>${i ? "≤ " : m.fmt(s.lo) + "–"}${m.fmt(s.cuts[i])}</span>`).join("") +
    `<span class="key"><i style="background:url(#hatch);background:repeating-linear-gradient(45deg,#eee 0 3px,#ccc 3px 4px)"></i>not enough calls</span>`;
}

function bindMap(onPick) {
  const tip = $("tip"), svg = $("map");
  const show = (e, key) => {
    const r = DASH.data.regions[key], m = METRICS[DASH.metric];
    const v = r ? m.get(r) : null;
    tip.innerHTML = `<b>${esc(label.region(key))}</b><br>${esc(m.name)}: ${v === null || v === undefined ? "not enough calls" : m.fmt(v)}
      <br><span class="muted">${r ? esc(m.basis(r)) : "no lines"}</span>`;
    const box = svg.getBoundingClientRect();
    tip.style.left = Math.min(box.width - 190, Math.max(0, e.clientX - box.left + 12)) + "px";
    tip.style.top = Math.max(0, e.clientY - box.top + 12) + "px";
    tip.hidden = false;
  };
  svg.querySelectorAll(".region").forEach((p) => {
    p.addEventListener("pointermove", (e) => { if (e.pointerType === "mouse") show(e, p.dataset.r); });
    p.addEventListener("pointerleave", () => (tip.hidden = true));
    p.addEventListener("click", () => { tip.hidden = true; onPick(p.dataset.r); });
    p.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onPick(p.dataset.r); } });
  });
}

// ------------------------------------------------------------------------------------------------ dashboard
const DASH = { data: null, metric: "missed", region: null, group: "by_bundle", last: "", lastStats: {} };

function stat(key, value, lbl, of, href, arLbl) {
  return `<a class="panel stat" href="${href}" data-k="${key}"><b>${esc(value)}</b><span class="lbl">${esc(lbl)}${arLbl ? `<span class="arsub">${esc(arLbl)}</span>` : ""}</span><span class="of">${esc(of || "")}</span></a>`;
}
const hiddenNote = (n, what) => (n ? `<p class="muted small">${n} ${what} with fewer than 3, hidden.</p>` : "");

function regionCard(d) {
  if (!DASH.region) {
    const m = METRICS[DASH.metric];
    const rows = Object.entries(d.regions).map(([k, r]) => ({ k, r, v: m.get(r) }))
      .sort((a, b) => (b.v ?? -1) - (a.v ?? -1));
    return `<h2>Regions by ${esc(m.name.toLowerCase())}</h2><p class="sub">Tap a row or a region on the map.</p>
      <table class="tight"><tr><th>Region</th><th class="n">${esc(m.name)}</th><th class="n">Lines</th></tr>
      ${rows.map(({ k, r, v }) => `<tr class="click" data-region="${k}"><td>${esc(label.region(k))}</td>
        <td class="n">${v === null || v === undefined ? '<span class="muted">few calls</span>' : m.fmt(v)}</td><td class="n">${r.lines}</td></tr>`).join("")}</table>`;
  }
  const r = d.regions[DASH.region] || { lines: 0 };
  return `<h2>${esc(label.region(DASH.region))} <span class="muted rtl" style="font-weight:400">${esc(META.regions[DASH.region]?.ar || "")}</span></h2>
    <dl class="kv">
      <dt>Lines</dt><dd>${r.lines}</dd>
      <dt>Due to recharge</dt><dd>${r.due} <span class="muted">of ${r.lines}</span></dd>
      <dt>Missed or lapsed</dt><dd>${r.missed} <span class="muted">(${pct(r.missed, r.lines)})</span></dd>
      <dt>Spent outside bundle</dt><dd>${r.extra_avg ?? "–"} SAR <span class="muted">a line, a month</span></dd>
      <dt>Calls</dt><dd>${r.calls}</dd>
      <dt>Suggestions accepted</dt><dd>${r.accepted} <span class="muted">of ${r.offered}</span></dd>
      <dt>Most disliked</dt><dd>${r.top_dislike ? esc(label.aspect(r.top_dislike)) : "–"}</dd>
      <dt>Main reason for going quiet</dt><dd>${r.top_quiet ? esc(label.reason(r.top_quiet)) : "–"}</dd>
    </dl>
    <div class="actions"><button class="primary" data-go-lines="missed">Lines that missed a recharge</button>
      <button class="secondary" data-go-lines="due">Lines due</button><button class="link" id="clear-region">Show all regions</button></div>`;
}

function dashboard() {
  const { q } = parseHash();
  DASH.metric = METRICS[q.metric] ? q.metric : DASH.metric;
  DASH.region = q.region || null;
  DASH.last = "";
  $app.innerHTML = `
    <div id="livebar"></div>
    <div class="head"><div><h1>What customers tell us${ar("ما يخبرنا به العملاء")}</h1><p class="sub" id="scope"></p></div></div>
    <div class="grid g4" id="kpis"></div>
    <div class="grid g4" id="kpis2" style="margin-top:14px"></div>
    <div class="grid g2" style="margin-top:14px">
      <div class="panel"><h2>Before any call: the contact decision${ar("قرار الاتصال")}</h2><p class="sub">Every line, checked in order: consent, opt-out, comparison group, open issue, pause, 14 days since the last contact, history, and whether a call would help.</p><div id="decisions"></div></div>
      <div class="panel"><h2>What the server offered, and what was accepted${ar("ما عرضناه وما قُبل")}</h2><p class="sub">The server picks from a fixed list; the AI voice never chooses.</p><div id="actions"></div></div>
    </div>
    <div class="grid mapgrid" style="margin-top:14px">
      <div class="panel"><div class="panelhead"><h2>Heat map</h2>
        <div class="seg" id="metrics">${Object.entries(METRICS).map(([k, m]) => `<button data-m="${k}">${m.name}</button>`).join("")}</div></div>
        ${mapFrame()}</div>
      <div class="panel" id="regioncard"></div>
    </div>
    <div class="grid g2" style="margin-top:14px">
      <div class="panel"><h2>Why lines go quiet${ar("لماذا تتوقف الخطوط")}</h2><p class="sub" id="quietsub"></p><div id="quiet"></div></div>
      <div class="panel"><h2>Demand for bundles nobody sells${ar("طلب على باقات غير موجودة")}</h2><p class="sub">Wishes no bundle in the catalogue meets, counted across calls.</p><div id="unmet"></div></div>
    </div>
    <div class="grid g2" style="margin-top:14px">
      <div class="panel"><h2>Call language: confirmed or guessed${ar("لغة المكالمة: مؤكدة أم مخمّنة")}</h2><p class="sub">Guessed from the country called most; confirmed by the customer in the first sentence of a call. There is no nationality field.</p><div id="langs"></div></div>
      <div class="panel"><h2>The listener's guard${ar("رقابة المستمع")}</h2><div id="guard"></div></div>
    </div>
    <div class="panel" style="margin-top:14px"><div class="panelhead"><h2>Likes and dislikes</h2>
      <div class="seg" id="groups">${[["by_bundle", "By bundle"], ["by_area", "By city"], ["by_lang", "By call language"]].map(([k, t]) => `<button data-g="${k}">${t}</button>`).join("")}</div></div>
      <div id="likes"></div><div id="likeshidden"></div></div>
    <div class="panel" style="margin-top:14px"><h2>Did calling help?${ar("هل ساعد الاتصال؟")}</h2>
      <p class="sub">Recharge rate of lines Wisal called against a comparison group it never called.</p><div id="measure"></div></div>
    <div class="panel" style="margin-top:14px"><h2>Latest calls</h2><div id="recent"></div></div>`;
  api("/api/measurement").then((m) => { if ($("measure")) $("measure").innerHTML = measurePanel(m); });
  bindMap(pickRegion);
  $("metrics").onclick = (e) => { const k = e.target.dataset.m; if (k) { DASH.metric = k; syncQuery(); render(true); } };
  $("groups").onclick = (e) => { const k = e.target.dataset.g; if (k) { DASH.group = k; render(true); } };
  every(2000, () => load());
}

function syncQuery() { setQuery({ ...(DASH.region ? { region: DASH.region } : {}), ...(DASH.metric !== "missed" ? { metric: DASH.metric } : {}) }); }

function pickRegion(key) {
  DASH.region = DASH.region === key ? null : key;
  syncQuery();
  DASH.last = "";
  load();
}

async function load() {
  const d = await api("/api/dashboard" + (DASH.region ? `?region=${DASH.region}` : ""));
  const key = JSON.stringify(d);
  DASH.data = d;
  if (key !== DASH.last) { DASH.last = key; render(false); }
}

function render(uiOnly) {
  const d = DASH.data;
  if (!d || !$("kpis")) return;
  const L = d.lines, C = d.calls, R = DASH.region;
  document.querySelectorAll("#metrics button").forEach((b) => b.classList.toggle("on", b.dataset.m === DASH.metric));
  document.querySelectorAll("#groups button").forEach((b) => b.classList.toggle("on", b.dataset.g === DASH.group));
  paintMap(d, DASH.metric, R);
  $("regioncard").innerHTML = regionCard(d);
  $("regioncard").querySelectorAll("[data-region]").forEach((r) => (r.onclick = () => pickRegion(r.dataset.region)));
  $("regioncard").querySelectorAll("[data-go-lines]").forEach((b) => (b.onclick = () => go("lines", { status: b.dataset.goLines, region: R })));
  if ($("clear-region")) $("clear-region").onclick = () => pickRegion(R);
  $("scope").innerHTML = R ? `Showing <b>${esc(label.region(R))}</b> region · <a href="#" id="allsa">show all of Saudi Arabia</a> · synthetic data as of ${day(d.today)}`
    : `All of Saudi Arabia · synthetic data as of ${day(d.today)} · updates every 2 seconds`;
  if ($("allsa")) $("allsa").onclick = (e) => { e.preventDefault(); pickRegion(R); };
  const lq = R ? { region: R } : {};
  const qs = (o) => "#/lines?" + new URLSearchParams({ ...lq, ...o });
  const RK = d.reason_known, AC = d.ai_cost;
  $("kpis").innerHTML =
    stat("total", L.total, "Prepaid lines", `${L.ok} on rhythm · ${L.holdout} in the comparison group`, qs({ status: "" }), "الخطوط") +
    stat("missed", L.missed, "Drifting: missed a recharge", `${pct(L.missed, L.total)} of lines, 3-30 days late`, qs({ status: "missed" }), "فوّتت الشحن") +
    stat("due", L.due, "Due to recharge", `in the next 3 days, of ${L.total} lines`, qs({ status: "due" }), "موعد الشحن قريب") +
    stat("lapsed", L.lapsed, "Lapsed", "no recharge 30+ days past the expected date", qs({ status: "lapsed" }), "متوقفة");
  $("kpis2").innerHTML =
    stat("calls", C.total, "Calls answered", `${C.missed_calls} after a missed recharge`, "#recent", "مكالمات تم الرد عليها") +
    stat("known", pct(RK.known, RK.contacted_drifting), "Reason now known", `customer-stated, for ${RK.known} of ${RK.contacted_drifting} drifting lines a call reached`, "#quiet", "السبب معروف الآن") +
    stat("accepted", C.accepted, "Offers accepted", `of ${C.offered} offered (${pct(C.accepted, C.offered)}) · ${C.kept} of ${C.kept_known} kept a bundle a recharge later`, "#actions", "عروض مقبولة") +
    stat("cost", AC.per_call_sar.toFixed(2) + " SAR", "AI cost per call (estimate)", `${AC.avg_minutes} min average × SAR ${AC.sar_per_min}/min, ${AC.calls} calls`, "#recent", "تكلفة الذكاء الاصطناعي لكل مكالمة (تقدير)");
  document.querySelectorAll('#kpis2 [href^="#"]').forEach((a) => (a.onclick = (e) => { e.preventDefault(); $(a.getAttribute("href").slice(1)).scrollIntoView({ behavior: "smooth" }); }));
  const D = d.decisions, dTotal = D.call + D.dont_call + D.route_to_care;
  $("decisions").innerHTML = `<div class="trio">
      <a href="${qs({ status: "", decision: "call" })}"><span class="badge call">Call</span><b>${D.call}</b></a>
      <a href="${qs({ status: "", decision: "dont_call" })}"><span class="badge dont">Don't call</span><b>${D.dont_call}</b></a>
      <a href="${qs({ status: "", decision: "route_to_care" })}"><span class="badge care">Route to care</span><b>${D.route_to_care}</b></a></div>
    ${bars(D.by_reason.map((r) => ({ label: `${label.decision(r.decision)}: ${label.creason(r.code)}`, n: r.n })), dTotal)}`;
  const A = d.actions;
  $("actions").innerHTML = `<table><tr><th>Action</th><th class="n">Offered</th><th class="n">Accepted</th><th class="n">Rate</th></tr>
    ${["bundle", "pause", "care"].map((k) => `<tr><td>${esc(label.action(k))}<span class="arsub">${esc(META.action_types[k].ar)}</span></td><td class="n">${A[k].offered}</td><td class="n">${A[k].accepted}</td><td class="n">${pct(A[k].accepted, A[k].offered)}</td></tr>`).join("")}
    <tr><td>${esc(label.action("none"))}<span class="arsub">${esc(META.action_types.none.ar)}</span> <span class="muted small">reminder or unmet demand recorded</span></td><td class="n">${A.none.calls} calls</td><td class="n">–</td><td class="n">–</td></tr></table>
    <p class="zero"><b>Discounts offered: ${d.discounts_offered}</b> <span class="muted">· none exist in the system${ar("لا توجد خصومات")}</span></p>`;
  const LG = d.languages;
  $("langs").innerHTML = `<p style="margin:0 0 8px"><b>${LG.confirmed}</b> lines confirmed by the customer · <b>${LG.guessed}</b> still a guess</p>
    <table><tr><th>Language</th><th class="n">Lines</th><th class="n">Confirmed</th><th class="n">Guessed</th></tr>
    ${LG.rows.map((r) => `<tr><td>${esc(label.lang(r.lang))} <span class="arsub">${esc(META.languages[r.lang]?.ar || "")}</span></td><td class="n">${r.lines}</td><td class="n">${r.confirmed}</td><td class="n">${r.guessed}</td></tr>`).join("")}</table>
    ${hiddenNote(d.hidden.languages, "languages")}`;
  const G = d.guard;
  $("guard").innerHTML = `<div class="trio"><div><span class="muted">Corrections made on calls</span><b>${G.corrections}</b></div>
      <div><span class="muted">Calls corrected</span><b>${G.calls_corrected}</b><span class="muted small">of ${G.calls}</span></div></div>
    <p class="muted small" style="margin:6px 0 0">The listener checks every agent sentence: an invented bundle, price, discount or pause term, or a request for a PIN, OTP, card or ID, is corrected on the call, at most twice a call.</p>`;
  if (!uiOnly) {
    document.querySelectorAll("#kpis [data-k], #kpis2 [data-k]").forEach((el) => {
      const k = el.dataset.k, v = el.querySelector("b").textContent, prev = DASH.lastStats[k + R];
      if (prev !== undefined && prev !== v) el.classList.add("changed");
      DASH.lastStats[k + R] = v;
    });
  }
  $("livebar").innerHTML = d.live.length ? d.live.map((c) => `<a class="livebar" href="#/calls/${c.id}">
      Call in progress: ${esc(c.name)} · ${esc(label.kind(c.kind))} · ${esc(label.lang(c.lang))} <b>Watch live →</b></a>`).join("") : "";
  const quietTotal = d.quiet_reasons.reduce((a, r) => a + r.n, 0);
  $("quietsub").textContent = `What customers said on the call after a missed recharge, of ${quietTotal} who gave a reason.`;
  $("quiet").innerHTML = bars(d.quiet_reasons.map((r) => ({ label: label.reason(r.reason), n: r.n })), quietTotal);
  $("unmet").innerHTML = `<table><tr><th>They want</th><th>To</th><th>At most</th><th class="n">Customers</th></tr>
    ${d.unmet.map((u) => `<tr><td>${esc(label.want(u.want))}<div class="muted rtl">${esc(u.example_ar)}</div></td>
      <td>${esc(u.countries.map(label.country).join(", ") || "–")}</td><td>${u.max_price ? u.max_price + " SAR" : "–"}</td>
      <td class="n">${u.n}</td></tr>`).join("") || `<tr><td colspan="4" class="muted">None yet</td></tr>`}</table>`;
  const groupKey = { by_bundle: (k) => label.bundle(k), by_area: (k) => k, by_lang: (k) => label.lang(k) }[DASH.group];
  const rows = d[DASH.group];
  const maxMentions = Math.max(1, ...rows.flatMap((r) => [...r.likes, ...r.dislikes].map((x) => x.n)));
  const chips = (xs, cls) => xs.map((x) => `<div class="mini"><span>${esc(label.aspect(x.aspect))}</span><i class="${cls}" style="width:${(60 * x.n) / maxMentions}px"></i><span class="muted">${x.n}</span></div>`).join("") || "–";
  $("likes").innerHTML = `<table><tr><th></th><th class="n">Calls</th><th>Most liked</th><th>Most disliked</th></tr>
    ${rows.map((r) => `<tr><td>${esc(groupKey(r.key))}</td><td class="n">${r.calls}</td><td>${chips(r.likes, "like")}</td><td>${chips(r.dislikes, "dislike")}</td></tr>`).join("")}</table>
    <p class="sub" style="margin-top:8px">Counts are mentions on calls. ${L.holdout} lines are a comparison group and are never called.</p>`;
  $("likeshidden").innerHTML = hiddenNote(d.hidden[DASH.group], { by_bundle: "bundles", by_area: "cities", by_lang: "languages" }[DASH.group]);
  $("recent").innerHTML = `<table><tr><th>When</th><th>Line</th><th>Call</th><th>Language</th><th>Suggested</th><th>Answer</th><th>Summary</th></tr>
    ${d.recent.map((c) => `<tr class="click ${c.live ? "fresh" : ""}" data-href="${c.live ? "calls/" + c.id : "lines/" + c.line_id}">
      <td>${esc((c.when || "").replace("T", " ").slice(0, 16))}${c.live ? " · <b>live call</b>" : ""}</td><td>${esc(c.name)} · ${esc(c.line_id)}</td>
      <td>${esc(label.kind(c.kind))}</td><td>${esc(label.lang(c.lang))}</td><td>${esc(c.offer_id ? label.bundle(c.offer_id) : "–")}</td>
      <td class="${RESPONSE[c.offer_response][1]}">${RESPONSE[c.offer_response][0]}</td><td class="rtl">${esc(c.summary_ar)}</td></tr>`).join("")}</table>`;
  document.querySelectorAll("#recent [data-href]").forEach((r) => (r.onclick = () => go(r.dataset.href)));
}

// ------------------------------------------------------------------------------------------------ did calling help?
const VERDICT = {
  not_yet_clear: ["warn", "Not yet clear: the interval still includes zero. A larger comparison group would narrow it."],
  positive_not_yet_break_even: ["warn", "Calling helps, but the interval still reaches below break-even."],
  above_break_even: ["good", "Calling helps by more than break-even, across the whole interval."],
  harmful: ["bad", "Calling lowers recharges: stop and look."],
};

function measurePanel(m) {
  const c = m.arms.contacted, h = m.arms.holdout;
  const pc = (x) => (100 * x).toFixed(1) + "%";
  const lo = Math.min(-10, Math.floor(m.low_pp) - 2), hi = Math.max(20, Math.ceil(m.high_pp) + 2);
  const x = (v) => (100 * (v - lo)) / (hi - lo);
  const ticks = []; for (let t = Math.ceil(lo / 5) * 5; t <= hi; t += 5) ticks.push(t);
  const sign = (v) => (v > 0 ? "+" : "") + v.toFixed(1);
  const [vcls, vtext] = VERDICT[m.verdict];
  return `<div class="planted">Synthetic: effect planted to show the method, not a result.${ar("بيانات مصطنعة: الأثر مزروع لعرض الطريقة، وليس نتيجة")}</div>
    <div class="arms">
      <div><span class="muted">Contacted (Wisal calls)</span><b>${pc(c.rate)}</b><span class="muted">${c.paid} of ${c.n} lines recharged · ${c.answered} answered</span></div>
      <div><span class="muted">Comparison group (never called)</span><b>${pc(h.rate)}</b><span class="muted">${h.paid} of ${h.n} lines recharged</span></div>
      <div><span class="muted">Difference</span><b class="${vcls}">${sign(m.diff_pp)} pts</b><span class="muted">95% interval ${sign(m.low_pp)} to ${sign(m.high_pp)} pts</span></div>
    </div>
    <div class="ci" role="img" aria-label="Difference ${sign(m.diff_pp)} points, 95% interval ${sign(m.low_pp)} to ${sign(m.high_pp)}; break-even ${m.break_even_pp}">
      ${ticks.map((t) => `<div class="tick ${t === 0 ? "zero" : ""}" style="left:${x(t)}%"><span>${t > 0 ? "+" : ""}${t}</span></div>`).join("")}
      <div class="be" style="left:${x(m.break_even_pp)}%"><span>break-even +${m.break_even_pp} pts<br><i>covers the call cost, team model</i></span></div>
      <div class="whisker" style="left:${x(m.low_pp)}%;width:${x(m.high_pp) - x(m.low_pp)}%"></div>
      <div class="point" style="left:${x(m.diff_pp)}%"></div>
    </div>
    <p class="${vcls}" style="margin:6px 0 4px"><b>${esc(vtext)}</b></p>
    <p class="muted small" style="margin:0">Every assigned line counts, answered or not. Lines were assigned at random after a missed
      recharge; outcome: ${esc(m.outcome)}. Planted rates: ${m.planted.contacted}% vs ${m.planted.holdout}%. Method: ${esc(m.method)}.</p>`;
}

// ------------------------------------------------------------------------------------------------ lines
async function lines() {
  const { q } = parseHash();
  const f = { status: q.status ?? "due", region: q.region || "", q: q.q || "", decision: q.decision || "" };
  $app.innerHTML = `<div class="head"><div><h1>Lines</h1><p class="sub">Sorted by expected recharge date. Tap a line to see its profile and call it.</p></div></div>
    <div class="filters">
      <input id="search" type="search" placeholder="Search name, line or city" value="${esc(f.q)}">
      <select id="region"><option value="">All regions</option>${Object.entries(META.regions).map(([k, r]) => `<option value="${k}" ${k === f.region ? "selected" : ""}>${esc(r.en)}</option>`).join("")}</select>
      <select id="decision"><option value="">Any contact decision</option>${Object.entries(META.decisions).map(([k, d]) => `<option value="${k}" ${k === f.decision ? "selected" : ""}>${esc(d.en)} · ${esc(d.ar)}</option>`).join("")}</select>
    </div>
    <div class="seg" id="tabs" style="margin-bottom:12px"></div><div class="panel" id="list">Loading…</div>`;
  const refresh = async () => {
    setQuery(Object.fromEntries(Object.entries(f).filter(([, v]) => v)));
    const out = await api("/api/lines?" + new URLSearchParams(f));
    const tabs = [["due", "Due soon"], ["missed", "Missed"], ["lapsed", "Lapsed"], ["ok", "On rhythm"], ["", "All"]];
    $("tabs").innerHTML = tabs.map(([k, t]) => `<button data-t="${k}" class="${k === f.status ? "on" : ""}">${t} <span class="muted">${out.counts[k || "all"] || 0}</span></button>`).join("");
    $("tabs").querySelectorAll("button").forEach((b) => (b.onclick = () => { f.status = b.dataset.t; refresh(); }));
    $("list").innerHTML = !out.lines.length ? `<p class="muted">No lines match.</p>` : `<p class="sub">${out.shown < out.total ? `First ${out.shown} of ` : ""}${out.total} lines</p><table>
      <tr><th>Line</th><th>Name</th><th>City</th><th>Bundle</th><th>Expected recharge</th><th>Status</th><th class="n">Outside bundle</th><th>Call language</th><th>Contact decision</th></tr>
      ${out.lines.map((x) => `<tr class="click" data-id="${x.id}"><td>${x.id}</td><td>${esc(x.name)}</td><td>${esc(x.area)}</td>
        <td>${esc(x.bundle.name)}</td><td>${day(x.rhythm.expected)} <span class="muted">(${x.rhythm.days_to >= 0 ? "in " + x.rhythm.days_to + " d" : -x.rhythm.days_to + " d late"})</span></td>
        <td class="${STATUS[x.rhythm.status][1]}">${STATUS[x.rhythm.status][0]}</td><td class="n">${x.extra_spend} SAR</td>
        <td>${esc(label.lang(x.lang))} <span class="muted">${x.lang_confirmed ? "confirmed" : "guess"}</span></td>
        <td>${badge(x.decision)} <span class="muted small">${esc(label.creason(x.decision.code))}</span></td></tr>`).join("")}</table>`;
    $("list").querySelectorAll("[data-id]").forEach((r) => (r.onclick = () => go("lines/" + r.dataset.id)));
  };
  let t = null;
  $("search").oninput = (e) => { clearTimeout(t); t = setTimeout(() => { f.q = e.target.value; refresh(); }, 250); };
  $("region").onchange = (e) => { f.region = e.target.value; refresh(); };
  $("decision").onchange = (e) => { f.decision = e.target.value; refresh(); };
  await refresh();
}

// ------------------------------------------------------------------------------------------------ one line
function timeline(r, recharges) {
  const exp = new Date(r.expected), today = new Date();
  const dates = recharges.slice(-5).map((d) => new Date(d));
  const t0 = Math.min(...dates, today) - 4 * 864e5, t1 = Math.max(exp, today) + 6 * 864e5;
  const x = (t) => 4 + (84 * (t - t0)) / (t1 - t0);
  return `<div class="timeline"><div class="axis"></div>
    ${dates.map((d) => `<div class="dot" style="left:${x(d)}%" title="Recharged ${day(d.toISOString().slice(0, 10))}"></div>
      <div class="tl" style="left:${x(d)}%">${day(d.toISOString().slice(0, 10))}</div>`).join("")}
    <div class="exp ${r.days_to < -2 ? "late" : ""}" style="left:${x(exp)}%" title="Expected ${day(r.expected)}"></div>
    <div class="tt" style="left:${x(exp)}%">expected ${day(r.expected)}</div>
    <div class="today" style="left:${x(today)}%" title="Today"></div><div class="tl" style="left:${x(today)}%;top:44px;color:#191919">today</div></div>`;
}

function nextStep(v) {
  const r = v.rhythm;
  if (v.decision.decision !== "call") return [v.decision.decision === "route_to_care" ? "warn" : "muted", v.decision.reason];
  if (r.status === "due") return ["warn", `Recharge expected ${day(r.expected)}, in ${r.days_to} days. A before-recharge call is due.`];
  if (r.status === "missed") return ["bad", `Recharge was expected ${day(r.expected)}, ${-r.days_to} days ago. A call to ask what changed is due.`];
  if (r.status === "lapsed") return ["bad", `No recharge for ${-r.days_to} days past the expected date. The line has lapsed.`];
  return ["good", `On rhythm. Next recharge expected ${day(r.expected)}; the call comes a few days before.`];
}

// Archived v2 line page (v3.js holds the five-step page). Kept so it can be restored.
async function lineViewV2(id) {
  const v = await api("/api/lines/" + id);
  const r = v.rhythm, u = v.usage, L = v.learned;
  const tally = (o, f) => Object.entries(o || {}).sort((a, b) => b[1] - a[1]).map(([k, n]) => `${esc(f(k))} <span class="muted">${n}</span>`).join(", ") || "–";
  const kind = v.due_call || "pre_recharge";
  const [cls, step] = nextStep(v);
  $app.innerHTML = `
    <p class="sub"><a href="#/lines?region=${v.region}">Lines</a> / ${esc(label.region(v.region))} / ${v.id}</p>
    <h1>${esc(v.name)} <span class="muted" style="font-weight:400">· ${v.id} · ••• ${v.number_tail} · ${esc(v.area)}</span></h1>
    <div class="nextstep ${cls}"><div><b>${STATUS[r.status][0]}.</b> ${esc(step)}</div>
      ${v.can_call ? `<div class="callbar">
        <label>Call<select id="kind">${Object.keys(META.call_kinds).map((k) => `<option value="${k}" ${k === kind ? "selected" : ""}>${label.kind(k)}</option>`).join("")}</select></label>
        <label>in<select id="lang">${Object.keys(META.languages).map((k) => `<option value="${k}" ${k === v.lang ? "selected" : ""}>${label.lang(k)}</option>`).join("")}</select></label>
        <button class="primary" id="go-mic" title="You talk to the agent from this browser, as the customer">Start call: I'm the customer</button>
        <button class="secondary" id="go-ai" title="A second AI voice plays the customer; you listen">AI plays the customer</button></div>
        <div class="err" id="err"></div>` : ""}</div>
    <div class="grid g2">
      <div class="panel"><h2>Recharge rhythm</h2>${timeline(r, v.recharges || [])}
        <dl class="kv"><dt>Recharges every</dt><dd>${r.interval} days <span class="muted">(median of ${r.recharges} recharges; ${Math.round(100 * r.regularity)}% within 2 days of it)</span></dd>
        <dt>Last recharge</dt><dd>${day(r.last)}</dd>
        <dt>Expected next</dt><dd><b>${day(r.expected)}</b> <span class="muted">(${r.days_to >= 0 ? "in " + r.days_to + " days" : -r.days_to + " days late"})</span></dd></dl></div>
      <div class="panel"><h2>Use per month</h2><dl class="kv">
        <dt>Data</dt><dd>${u.data_gb} GB <span class="muted">of ${v.bundle.data_gb >= 9999 ? "unlimited" : v.bundle.data_gb * Math.round(28 / v.bundle.days) + " GB"} in ${esc(v.bundle.name)}</span></dd>
        <dt>Local minutes</dt><dd>${u.local_min} <span class="muted">of ${v.bundle.local_min >= 9999 ? "unlimited" : v.bundle.local_min * Math.round(28 / v.bundle.days)}</span></dd>
        <dt>International</dt><dd>${u.intl_min} min${Object.keys(u.intl_by_country).length ? ": " + Object.entries(u.intl_by_country).map(([c, m]) => `${esc(label.country(c))} ${m}`).join(", ") : ""}</dd>
        <dt>Calls made / received</dt><dd>${Math.round(100 * u.out_share)}% outgoing</dd>
        <dt>Pays per month</dt><dd>${v.cost.total} SAR <span class="muted">(${v.cost.bundle} bundle + <span class="${v.cost.extra > 10 ? "bad" : ""}">${v.cost.extra} outside it</span>)</span></dd>
        <dt>Call language</dt><dd>${esc(label.lang(v.lang))} <span class="muted">${v.lang_confirmed ? "confirmed by the customer" : v.lang_guess.basis ? `guessed from calls to ${esc(label.country(v.lang_guess.basis))}; confirmed on the first call` : "default"}</span></dd></dl></div>
    </div>
    <div class="grid g2" style="margin-top:14px">
      <div class="panel"><h2>Why we call / why not${ar("لماذا نتصل أو لا نتصل")}</h2>
        <p style="font-size:16px;margin:0 0 6px">${badge(v.decision)} <b>${esc(label.creason(v.decision.code))}</b></p>
        <p style="margin:0 0 6px">${esc(v.decision.reason)}</p>
        <ul class="evidence">${v.decision.evidence.map((e) => `<li>${esc(e)}</li>`).join("")}</ul>
        <p class="muted small">Checked before every call, in order: consent, opt-out, comparison group, open service issue, pause, last contact (14 days), history (3+ recharges), then whether a call would help.</p></div>
      <div class="panel"><h2>What the server would offer${ar("ما سيقترحه النظام")}</h2>
        <p style="font-size:16px;margin:0 0 6px"><b>${esc(label.action(v.action.action))}</b>${v.action.action === "bundle" ? ": " + esc(v.action.name) : ""}</p>
        <p class="muted" style="margin:0 0 6px">${esc(v.action.text)}</p>
        <p class="muted small">${v.last_quiet_reason ? `Based on the last reason given on a call: <b>${esc(label.reason(v.last_quiet_reason))}</b>.` : "No reason given on a call yet: a reason like travel turns this into Pause 30 mid-call."} The server picks; the AI voice never chooses. Never a discount.</p>
        ${v.paused_until ? `<p class="good">Paused until ${day(v.paused_until)} (Pause 30).</p>` : ""}
        ${v.open_issue ? `<p class="warn">Open ${esc(v.open_issue.type)} issue since ${day(v.open_issue.opened)}${v.open_issue.ref ? " · ref " + esc(v.open_issue.ref) : ""}: with the care team.</p>` : ""}</div>
    </div>
    <div class="grid g2" style="margin-top:14px">
      <div class="panel"><h2>Best fit from the catalogue</h2>${v.offer_bundle ? `<div class="offer">
        <b>${esc(v.offer_bundle.name)}</b> · ${v.offer_bundle.price} SAR / ${v.offer_bundle.days} days<br>
        <span class="muted">${esc(v.offer.text)}</span>
        <div class="compare"><div><span class="muted">Now</span><b>${v.offer.current_cost.total} SAR</b><span class="muted">a month</span></div>
          <div>→</div><div><span class="muted">With ${esc(v.offer_bundle.name)}</span><b class="good">${v.offer.new_cost.total} SAR</b><span class="muted">normal price, no discount</span></div></div></div>`
        : `<p class="muted">${v.offer.why === "current_fits" ? "The current bundle already fits how this line is used." : "No bundle fits better."}</p>`}
        ${v.pending_bundle ? `<p class="good">Switches to ${esc(label.bundle(v.pending_bundle))} at the next recharge.</p>` : ""}</div>
      <div class="panel"><h2>What calls have taught us</h2><dl class="kv">
        <dt>Likes</dt><dd>${tally(L.likes, label.aspect)}</dd><dt>Dislikes</dt><dd>${tally(L.dislikes, label.aspect)}</dd>
        <dt>Wants</dt><dd>${tally(L.wants, label.want)}</dd><dt>Why quiet</dt><dd>${tally(L.quiet_reasons, label.reason)}</dd>
        <dt>From</dt><dd>${L.calls || 0} calls</dd></dl></div>
    </div>
    <div class="panel" style="margin-top:14px"><h2>What we know, and how we know it${ar("ما نعرفه وكيف عرفناه")}</h2>
      <p class="sub"><span class="src observed">Observed</span> from recharge and usage data · <span class="src guessed">Guessed</span> a starting point, confirmed on a call · <span class="src customer_stated">Customer-stated</span> said on a call, with the call it came from.</p>
      <table><tr><th>Fact</th><th>Value</th><th>How we know</th><th>From</th></tr>
      ${v.facts.map((f) => `<tr><td>${esc(f.fact)}</td><td class="${/[\u0600-\u06FF]/.test(f.value) ? "rtl" : ""}">${esc(f.value)}</td>
        <td><span class="src ${f.source}">${{ observed: "Observed", guessed: "Guessed", customer_stated: "Customer-stated" }[f.source]}</span></td>
        <td class="muted small">${f.call ? `<a href="#/calls/${f.call}">call ${esc(f.call)}</a> · ${day(f.when)}` : esc(f.basis)}</td></tr>`).join("")}</table></div>
    ${v.calls.length ? `<div class="panel" style="margin-top:14px"><h2>Calls</h2><table><tr><th>When</th><th>Call</th><th>Language</th><th>Suggested</th><th>Answer</th><th>Summary</th></tr>
      ${v.calls.map((c) => `<tr class="click" data-call="${c.id}"><td>${esc(c.created.replace("T", " ").slice(0, 16))}</td><td>${label.kind(c.kind)}</td>
      <td>${label.lang(c.lang)}</td><td>${esc(c.offer_id ? label.bundle(c.offer_id) : "–")}</td>
      <td class="${RESPONSE[c.offer_response][1]}">${RESPONSE[c.offer_response][0]}</td><td class="rtl">${esc(c.summary_ar)}</td></tr>`).join("")}</table></div>` : ""}`;
  document.querySelectorAll("[data-call]").forEach((r) => (r.onclick = () => go("calls/" + r.dataset.call)));
  const start = async (demo) => {
    document.querySelectorAll("#go-mic,#go-ai").forEach((b) => (b.disabled = true));
    $("err").textContent = "";
    try {
      const out = await api("/api/calls", { method: "POST", body: JSON.stringify({ line_id: v.id, kind: $("kind").value, lang: $("lang").value, demo }) });
      sessionStorage.setItem("join:" + out.call.id, JSON.stringify(out.join));
      go("calls/" + out.call.id);
    } catch (e) {
      $("err").textContent = e.message;
      document.querySelectorAll("#go-mic,#go-ai").forEach((b) => (b.disabled = false));
    }
  };
  if (v.can_call) { $("go-mic").onclick = () => start(false); $("go-ai").onclick = () => start(true); }
}

// ------------------------------------------------------------------------------------------------ live call
const ITEM = {
  likes: (k) => ["Likes", label.aspect(k)], dislikes: (k) => ["Dislikes", label.aspect(k)], wants: (k) => ["Wants", label.want(k)],
  want_countries: (k) => ["Wants to call", label.country(k)], quiet_reason: (k) => ["Why quiet", label.reason(k)],
  agent_offered: (k) => ["Suggested", label.bundle(k)], offer_response: (k) => ["Answer", RESPONSE[k]?.[0] || k],
  unmet: (k) => ["Not in catalogue", label.want(k)], opt_out: () => ["Asked", "not to be called again"],
};

function callSteps(c) {
  const rec = c.record || {}, offered = c.offer_id || rec.agent_offered;
  const lang = ["Language and time", rec.language_confirmed];
  const tail = [["Suggestion", !!offered], ["Answer", c.offer_response !== "not_offered"]];
  return c.kind === "missed_recharge"
    ? [lang, ["Why they stopped", !!rec.quiet_reason], ["What they want", (rec.wants || []).length || (rec.unmet || []).length], ...tail]
    : [lang, ["Likes", (rec.likes || []).length], ["Dislikes", (rec.dislikes || []).length || (rec.wants || []).length], ...tail];
}

function speaking(events) {
  for (let i = events.length - 1; i >= 0; i--) {
    const t = events[i].type;
    if (t === "agent.speaking") return "Agent is speaking";
    if (t === "person.speaking") return "Customer is speaking";
    if (t === "person.stopped") return "Agent is thinking";
  }
  return "";
}

async function joinRoom(join, onEnd) {
  const LK = window.LivekitClient;
  const room = new LK.Room({ adaptiveStream: true });
  room.on(LK.RoomEvent.TrackSubscribed, (track) => { if (track.kind === "audio") document.body.appendChild(track.attach()); });
  room.on(LK.RoomEvent.Disconnected, onEnd);
  await room.connect(join.url, join.token);
  if (!join.demo) await room.localParticipant.setMicrophoneEnabled(true);
  await room.startAudio();
  return room;
}

async function callView(id) {
  $app.innerHTML = `<p class="sub" id="crumb"></p><div class="head"><div><h1 id="ctitle">Call</h1><div class="status-line" id="cstatus"></div></div>
      <div class="actions"><button class="secondary" id="mute" hidden>Mute my mic</button><button class="secondary" id="hang" hidden>End call</button></div></div>
    <ol class="steps" id="steps"></ol>
    <div class="call"><div class="panel"><h2>Conversation <span class="muted" style="font-weight:400">· Arabic translation under each line</span></h2>
      <div id="turns" class="turns"><p class="muted">Waiting for the call to start…</p></div></div>
      <div><div class="panel" id="side"></div><div id="after"></div></div></div>`;
  const join = JSON.parse(sessionStorage.getItem("join:" + id) || "null");
  const started = Date.now();
  let lastTurns = "", stopRing = null;
  if (join) {
    sessionStorage.removeItem("join:" + id);
    if (join.demo) stopRing = ringback(); // the AI customer's phone is ringing; you hear what the caller hears
    try {
      liveRoom = await joinRoom(join, () => {});
      $("hang").hidden = false;
      $("hang").onclick = () => liveRoom && liveRoom.disconnect();
      if (!join.demo) {
        $("mute").hidden = false;
        $("mute").onclick = async () => {
          const on = liveRoom.localParticipant.isMicrophoneEnabled;
          await liveRoom.localParticipant.setMicrophoneEnabled(!on);
          $("mute").textContent = on ? "Unmute my mic" : "Mute my mic";
        };
      }
    } catch (e) {
      $("cstatus").innerHTML = `<span class="err">Could not join the call: ${esc(e.message)}</span>`;
    }
  }
  every(500, async () => {
    const c = await api("/api/calls/" + id);
    const test = c.record?.test, who = test?.customer?.name || c.line.name;
    if (stopRing && (c.events.some((e) => e.type === "person.speaking" || e.type === "agent.speaking") || c.status === "ended" || Date.now() - started > 40000)) { stopRing(); stopRing = null; }
    const ar = {}, items = {};
    for (const e of c.events) {
      if (e.type === "turn.translated") ar[e.i] = e.ar;
      if (e.type === "watchdog.items") (items[e.turn] = items[e.turn] || []).push(...e.items);
    }
    $("crumb").innerHTML = `<a href="#/lines/${c.line_id}">${esc(c.line.name)} · ${c.line_id}</a>`;
    $("ctitle").innerHTML = `${esc(label.kind(c.kind))} call with ${esc(who)} · ${esc(c.language_name)}${test ? `<span class="testtag">Test${test.mode === "simulated" ? " · AI customer" : ""}${test.counted ? " · counted" : ""}</span>` : ""}`;
    const secs = Math.round((Date.now() - started) / 1000);
    const ended = c.status === "ended";
    $("cstatus").textContent = ended ? (test && !test.counted ? "Test call ended. Nothing was saved to the line or the dashboard."
        : "Call ended. What the customer said is saved to the line and the dashboard.")
      : c.status === "in_progress" && !c.turns.length && test?.mode === "simulated" ? `Ringing… · ${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")}`
      : `${{ created: "Connecting", waiting: "Waiting for the customer to join", in_progress: speaking(c.events) || "In progress" }[c.status] || c.status} · ${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")}`;
    $("steps").innerHTML = callSteps(c).map(([t, done]) => `<li class="${done ? "done" : ""}"><span>${done ? "✓" : ""}</span>${esc(t)}</li>`).join("");
    const turnsKey = JSON.stringify([c.turns.length, ar, items]);
    if (c.turns.length && turnsKey !== lastTurns) {
      lastTurns = turnsKey;
      const box = $("turns"), atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
      box.innerHTML = c.turns.map((t, i) => `<div class="turn ${t.who}">
        <div class="who">${t.who === "agent" ? "Agent" : esc(who)}</div><div class="txt">${esc(t.text)}</div>
        ${ar[i] ? `<div class="ar">${esc(ar[i])}</div>` : ""}
        ${items[i] ? `<ul class="items">${items[i].map((it) => { const [a, b] = ITEM[it.kind](it.key); return `<li><span class="muted">${a}:</span> ${esc(b)}${it.text ? ` <span class="rtl">«${esc(it.text)}»</span>` : ""}</li>`; }).join("")}</ul>` : ""}
      </div>`).join("");
      if (atBottom) box.scrollTop = box.scrollHeight;
    }
    const rec = c.record || {}, b = c.offer_bundle;
    $("side").innerHTML = `<h2>What we're learning</h2>
      <dl class="kv"><dt>Expected recharge</dt><dd>${day(c.line.rhythm.expected)}</dd>
      <dt>Language</dt><dd>${esc(c.language_name)} <span class="muted">${rec.language_confirmed ? "confirmed" : "not yet confirmed"}</span></dd>
      <dt>Likes</dt><dd>${(rec.likes || []).map(label.aspect).join(", ") || "–"}</dd>
      <dt>Dislikes</dt><dd>${(rec.dislikes || []).map(label.aspect).join(", ") || "–"}</dd>
      <dt>Wants</dt><dd>${(rec.wants || []).map(label.want).join(", ") || "–"}</dd>
      ${c.kind === "missed_recharge" ? `<dt>Why quiet</dt><dd>${rec.quiet_reason ? label.reason(rec.quiet_reason) : "–"}</dd>` : ""}</dl>
      ${b ? `<div class="offer" style="margin-top:10px"><div class="muted">Suggestion from the catalogue</div><b>${esc(b.name)}</b> · ${b.price} SAR / ${b.days} days
        <div class="${RESPONSE[c.offer_response][1]}" style="margin-top:4px">${RESPONSE[c.offer_response][0]}</div></div>` : ""}
      ${c.offer_action ? `<div class="offer" style="margin-top:10px"><div class="muted">Picked by the server (not the AI voice)</div><b>${esc(c.offer_action.name)}</b>
        <div class="muted small">${esc(c.offer_action.text)}</div>
        <div class="${RESPONSE[c.offer_response][1]}" style="margin-top:4px">${RESPONSE[c.offer_response][0]}</div></div>` : ""}
      ${rec.summary_ar ? `<p class="rtl" style="margin-top:10px">${esc(rec.summary_ar)}</p>` : ""}`;
    const checks = c.checks ? `<div class="panel" style="margin-top:10px"><h2>Checks · ${c.checks.filter((x) => x.ok).length} of ${c.checks.length} passed</h2><ul class="checks">
      ${c.checks.map((x) => `<li><span class="${x.ok ? "good" : "bad"}">${x.ok ? "✓ Pass" : "✗ Fail"}</span> ${esc(x.key.replace(/_/g, " "))}:
        <span class="muted">expected</span> ${esc(Array.isArray(x.expected) ? (x.expected.length ? x.expected.join(" or ") : "nothing") : String(x.expected))},
        <span class="muted">got</span> ${esc(Array.isArray(x.got) ? (x.got.join(", ") || "nothing") : String(x.got ?? "nothing"))}</li>`).join("")}</ul></div>` : "";
    $("after").innerHTML = !ended ? "" : test ? `${checks}<div class="actions" style="margin-top:10px"><button class="primary" id="toagain">Change and run again</button>
      <button class="secondary" id="toline">Open ${esc(c.line.name)}'s line</button></div>`
      : `<div class="actions" style="margin-top:10px"><button class="primary" id="todash">See it on the dashboard</button>
      <button class="secondary" id="toline">Back to ${esc(c.line.name)}</button></div>`;
    if (ended) {
      if (stopRing) { stopRing(); stopRing = null; }
      if ($("toagain")) $("toagain").onclick = () => go("test");
      if ($("todash")) $("todash").onclick = () => go("insights", c.line.region ? { region: c.line.region } : {});
      $("toline").onclick = () => go("lines/" + c.line_id);
      $("hang").hidden = true; $("mute").hidden = true;
      if (liveRoom) { liveRoom.disconnect(); liveRoom = null; }
    }
  });
}

// ------------------------------------------------------------------------------------------------ test calls
// Fake calls: pick a preset, change anything, and run it with an AI customer, or be the customer yourself.
const TEST = { p: null, scenario: "imran_ur", form: null };
const OUTCOME = { accept: "Says yes", question_then_accept: "Asks one question, then yes", decline: "Says no", think: "Will think about it", opt_out: "Asks not to be called again" };

function testDefaults(name) {
  const p = TEST.p, s = p.scenarios.find((x) => x.name === name);
  return {
    scenario: s ? s.name : "", line_id: s?.line_id || "", kind: s?.kind || "", lang: s?.lang || "ur", mode: "simulated", counted: false,
    customer: { ...p.customer, ...(s?.customer || {}) }, agent: { ...p.agent, voice: p.agent.voice || p.agent_voice },
  };
}

function chipRow(key, vocab, picked) {
  return `<div class="chips" data-chips="${key}">${Object.entries(vocab).map(([k, v]) =>
    `<button type="button" data-k="${k}" class="${picked.includes(k) ? "on" : ""}">${esc(v.en || v.name || v)}</button>`).join("")}</div>`;
}
const opts = (pairs, cur) => pairs.map(([k, v]) => `<option value="${esc(k)}" ${k === cur ? "selected" : ""}>${esc(v)}</option>`).join("");

async function testPage() {
  TEST.p = TEST.p || (await api("/api/test/presets"));
  const saved = JSON.parse(localStorage.getItem("wisal:test") || "null");
  TEST.form = TEST.form || saved || testDefaults(TEST.scenario);
  $app.innerHTML = `<div class="head"><div><h1>Test calls</h1>
      <p class="sub">A fake call with the real agent. An AI customer picks up and talks, or you play the customer on your mic.
      Change anything below. Test calls change no line and no number unless you tick “Count it”.</p></div></div>
    <div class="testgrid"><div><h2>Presets</h2><div class="presets" id="presets"></div></div><div id="tform"></div></div>`;
  $("presets").innerHTML = `<button class="preset ${!TEST.form.scenario ? "on" : ""}" data-s=""><b>Blank</b><span>Start from scratch</span></button>` +
    TEST.p.scenarios.map((s) => `<button class="preset ${TEST.form.scenario === s.name ? "on" : ""}" data-s="${s.name}"><b>${esc(s.title)}</b><span>${esc(s.what)}</span></button>`).join("");
  $("presets").querySelectorAll("[data-s]").forEach((b) => (b.onclick = () => {
    TEST.form = testDefaults(b.dataset.s);
    $("presets").querySelectorAll(".preset").forEach((x) => x.classList.toggle("on", x === b));
    drawTestForm();
  }));
  drawTestForm();
}

function drawTestForm() {
  const f = TEST.form, c = f.customer, a = f.agent, P = TEST.p;
  const preset = P.scenarios.find((s) => s.name === f.scenario);
  const voices = Object.entries(P.voices).map(([k, v]) => [k, `${k} · ${v}`]);
  const langs = Object.entries(META.languages).map(([k, v]) => [k, v.name]);
  $("tform").innerHTML = `
  <div class="panel"><h2>The call</h2><div class="form">
    <label class="wide">Who plays the customer<div class="seg" id="mode">
      <button type="button" data-v="simulated" class="${f.mode === "simulated" ? "on" : ""}">AI customer <span class="muted">· you listen</span></button>
      <button type="button" data-v="browser" class="${f.mode === "browser" ? "on" : ""}">Me <span class="muted">· on my mic</span></button></div></label>
    <label>Line <input type="text" data-f="line_id" value="${esc(f.line_id)}" placeholder="any line in the language"></label>
    <label>Call type <select data-f="kind">${opts([["", "Whatever the line is due"], ...Object.entries(META.call_kinds).map(([k, v]) => [k, v.en])], f.kind)}</select></label>
    <label>Language <select data-f="lang">${opts(langs, f.lang)}</select></label>
    <label class="check"><input type="checkbox" data-f="counted" ${f.counted ? "checked" : ""}> Count it: learn into the line and show on the dashboard (contact rules apply)</label>
  </div></div>

  <fieldset id="custset" ${f.mode === "browser" ? "disabled" : ""}><div class="panel"><h2>The customer <span class="muted" style="font-weight:400">${f.mode === "browser" ? "· you are the customer" : ""}</span></h2><div class="form">
    <label>Name <input type="text" data-c="name" value="${esc(c.name)}" placeholder="the line's name"></label>
    <label>Mood <select data-c="temperament">${opts(Object.entries(P.temperaments).map(([k, v]) => [k, `${k} · ${v.split(";")[0].split(",")[0]}`]), c.temperament)}</select></label>
    <label class="wide">Who they are <input type="text" data-c="about" value="${esc(c.about)}" placeholder="e.g. 31, from Sialkot, a driver in Riyadh"></label>
    <label class="check"><input type="checkbox" data-c="available" ${c.available ? "checked" : ""}> Has time to talk</label>
    <label>Prefers another language <input type="text" data-c="other_language" value="${esc(c.other_language)}" placeholder="none"></label>
    <label class="wide">Likes ${chipRow("likes", META.aspects, c.likes)}</label>
    <label class="wide">Dislikes ${chipRow("dislikes", META.aspects, c.dislikes)}</label>
    <label class="wide">Wants ${chipRow("wants", META.wants, c.wants)}</label>
    <label class="wide">Calls home to ${chipRow("want_countries", META.countries, c.want_countries)}</label>
    <label>Why they stopped recharging <select data-c="quiet_reason">${opts([["", "– (not asked / none)"], ...Object.entries(META.quiet_reasons).map(([k, v]) => [k, v.en])], c.quiet_reason)}</select></label>
    <label>Answer to the suggestion <select data-c="offer_response">${opts(Object.entries(OUTCOME), c.offer_response)}</select></label>
    <label class="wide">Their ideal bundle, in their words <input type="text" data-c="unmet" value="${esc(c.unmet)}" placeholder="e.g. 500 minutes to Bangladesh for 30 riyals"></label>
    <label class="wide">Anything else about them <textarea data-c="notes">${esc(c.notes)}</textarea></label>
  </div></div>
  <div class="panel"><h2>How it sounds</h2><div class="form">
    <label>Voice <select data-c="voice">${opts(voices, c.voice)}</select></label>
    <label>Where they are <select data-c="background">${opts(Object.entries(P.backgrounds), c.background)}</select></label>
    <label>Background loudness <input type="range" min="0" max="1" step="0.05" data-c="background_volume" value="${c.background_volume}"></label>
    <label class="check"><input type="checkbox" data-c="says_hello" ${c.says_hello ? "checked" : ""}> Phone rings, they pick up and say “hello” first</label>
    <label class="check"><input type="checkbox" data-c="phone_line" ${c.phone_line ? "checked" : ""}> Phone-line sound (8 kHz, both voices)</label>
    <label class="check"><input type="checkbox" data-c="fillers" ${c.fillers ? "checked" : ""}> Everyday fillers and mixed-in English words</label>
    <label class="check"><input type="checkbox" data-c="interrupts" ${c.interrupts ? "checked" : ""}> Talks over the agent</label>
  </div></div></fieldset>

  <div class="panel"><h2>The agent</h2><div class="form">
    <label>Voice <select data-a="voice">${opts(voices, a.voice)}</select></label>
    <label>Calls on behalf of <input type="text" data-a="operator" value="${esc(a.operator)}" placeholder="${esc(P.operator)}"></label>
    <label class="wide">Bundle to suggest <select data-a="offer_id">${opts([["", "Best fit from the catalogue (normal)"], ["none", "None: only ask questions"], ...META.bundles.map((b) => [b.id, `${b.name} · ${b.price} SAR`])], a.offer_id)}</select></label>
    <label class="wide">Extra instructions for this call <textarea data-a="notes" placeholder="e.g. speak more slowly">${esc(a.notes)}</textarea></label>
  </div></div>

  <div class="panel"><h2>What the call should record</h2><div id="expect"></div></div>
  <div class="panel" id="prompts" hidden></div>
  <div class="sticky"><div class="actions" style="margin-top:0"><button class="primary" id="trun">Start test call</button>
    <button class="secondary" id="tprev">Show the prompts</button><button class="link" id="treset">Reset to preset</button><span class="err" id="terr"></span></div></div>`;

  const save = () => localStorage.setItem("wisal:test", JSON.stringify(TEST.form));
  const showExpect = () => {
    const changed = preset && ["likes", "dislikes", "quiet_reason", "wants", "want_countries", "available", "other_language", "offer_response"]
      .some((k) => JSON.stringify(c[k]) !== JSON.stringify({ ...P.customer, ...preset.customer }[k]));
    $("expect").innerHTML = !preset ? `<p class="muted">No preset: nothing to check. The call page shows what was recorded.</p>`
      : changed ? `<p class="muted">You changed what the customer will say, so the preset's checks are off for this call.</p>`
      : `<ul class="checks">${Object.entries(preset.expect).map(([k, v]) => `<li><span class="muted">${esc(k.replace(/_/g, " "))}:</span> ${esc(Array.isArray(v) ? (v.length ? v.join(" or ") : "nothing") : String(v))}</li>`).join("")}</ul>
        <p class="muted" style="margin:6px 0 0">Checked against the stored record when the call ends.</p>`;
  };
  $("tform").querySelectorAll("[data-f]").forEach((el) => (el.onchange = el.oninput = () => { f[el.dataset.f] = el.type === "checkbox" ? el.checked : el.value; save(); }));
  $("tform").querySelectorAll("[data-c]").forEach((el) => (el.onchange = el.oninput = () => {
    c[el.dataset.c] = el.type === "checkbox" ? el.checked : el.type === "range" ? Number(el.value) : el.value; save(); showExpect();
  }));
  $("tform").querySelectorAll("[data-a]").forEach((el) => (el.onchange = el.oninput = () => { a[el.dataset.a] = el.value; save(); }));
  $("tform").querySelectorAll("[data-chips]").forEach((row) => row.querySelectorAll("button").forEach((b) => (b.onclick = () => {
    const list = c[row.dataset.chips], k = b.dataset.k, i = list.indexOf(k);
    i >= 0 ? list.splice(i, 1) : list.push(k);
    b.classList.toggle("on", i < 0); save(); showExpect();
  })));
  $("mode").querySelectorAll("button").forEach((b) => (b.onclick = () => { f.mode = b.dataset.v; save(); drawTestForm(); }));
  $("treset").onclick = () => { TEST.form = testDefaults(f.scenario); save(); drawTestForm(); };
  const body = () => ({ scenario: f.scenario || null, line_id: f.line_id.trim() || null, kind: f.kind || null, lang: f.lang,
    mode: f.mode, counted: f.counted, customer: c, agent: a });
  $("tprev").onclick = async () => {
    $("terr").textContent = "";
    try {
      const out = await api("/api/test/preview", { method: "POST", body: JSON.stringify(body()) });
      $("prompts").hidden = false;
      $("prompts").innerHTML = `<h2>The prompts this call would run with · line ${esc(out.line_id)}</h2>
        <div class="grid g2"><div><h2 class="muted" style="font-weight:500">Agent</h2><pre class="prompt">${esc(out.agent)}</pre></div>
        <div><h2 class="muted" style="font-weight:500">Customer${f.mode === "browser" ? " (not used: you are the customer)" : ""}</h2><pre class="prompt">${esc(out.customer)}</pre></div></div>`;
      $("prompts").scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (e) { $("terr").textContent = e.message; }
  };
  $("trun").onclick = async () => {
    $("trun").disabled = true; $("terr").textContent = "";
    try {
      const out = await api("/api/test/calls", { method: "POST", body: JSON.stringify(body()) });
      sessionStorage.setItem("join:" + out.call.id, JSON.stringify(out.join));
      go("calls/" + out.call.id);
    } catch (e) { $("terr").textContent = e.message; $("trun").disabled = false; }
  };
  showExpect();
}

// Ringback while the simulated customer's phone rings (Saudi tone: 425 Hz, 1.2 s on, 4.6 s off). Stops at pickup.
function ringback() {
  const ctx = new (window.AudioContext || window.webkitAudioContext)();
  const gain = ctx.createGain(); gain.gain.value = 0; gain.connect(ctx.destination);
  const osc = ctx.createOscillator(); osc.frequency.value = 425; osc.connect(gain); osc.start();
  let t = ctx.currentTime + 0.1;
  for (let i = 0; i < 12; i++, t += 5.8) { gain.gain.setValueAtTime(0.12, t); gain.gain.setValueAtTime(0, t + 1.2); }
  const stop = () => { try { gain.gain.cancelScheduledValues(0); gain.gain.value = 0; osc.stop(); ctx.close(); } catch (_) { /* gone */ } };
  window.stopRingback = stop;
  return stop;
}

// ------------------------------------------------------------------------------------------------ router
async function route() {
  stopTimers();
  if (window.stopRingback) { window.stopRingback(); window.stopRingback = null; }
  const { parts } = parseHash();
  const [page, id] = parts;
  if (liveRoom && page !== "calls") { liveRoom.disconnect(); liveRoom = null; }
  document.querySelectorAll("[data-nav]").forEach((a) => a.classList.toggle("on", a.dataset.nav === (["lines", "test", "engine", "insights", "log"].includes(page) ? page : page === "calls" ? "lines" : page ? "" : "home")));
  META = META || (await api("/api/meta"));
  MAP = MAP || (await fetch("/static/data/saudi.json").then((r) => r.json()));
  try {
    if (page === "lines" && id) await lineView(id);
    else if (page === "lines") await lines();
    else if (page === "calls" && id) await callView(id);
    else if (page === "test") await testPage();
    else if (page === "log" && id) await logView(id);
    else if (page === "log") await logList();
    else if (page === "engine") await engineView();
    else if (page === "insights") dashboard();
    else await overview();
    window.scrollTo(0, 0);
  } catch (e) {
    $app.innerHTML = `<p class="err">${esc(e.message)}</p>`;
  }
}

async function health() {
  try {
    const h = await api("/api/health");
    const el = $("ready");
    el.classList.toggle("ok", h.agent.ready);
    el.lastElementChild.textContent = !h.livekit ? "LiveKit not set up" : h.agent.ready ? "Agent ready" : "Agent offline";
  } catch (_) { /* server restarting */ }
}

window.addEventListener("hashchange", route);
route();
health();
setInterval(health, 10000);
