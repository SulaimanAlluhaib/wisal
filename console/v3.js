// Wisal console v3: the guided pages. "How it works" (the loop with live numbers), one line in five steps, and the
// engine (groups, experiments, campaigns). Loaded before app.js; uses its helpers (api, esc, label, day, go, $app).
"use strict";

const STEPS = [
  ["observe", "Observe", "يرصد", "Recharge rhythm, use and calling pattern, from data the operator already holds"],
  ["decide", "Decide", "يقرّر", "Call, don't call, or send to the care team, rule by rule"],
  ["ask", "Ask", "يسأل", "A call in the customer's language that asks what the data cannot see: why"],
  ["act", "Act", "يعالج", "The server picks one action from the catalogue. Never a discount"],
  ["learn", "Learn and measure", "يتعلّم ويقيس", "Every answer updates the profile and the groups; a never-called group measures the effect"],
];
const STAGE = [
  ["L-0001", "Missed a recharge by 6 days. Calls Pakistan. Urdu is only a guess until he confirms it."],
  ["L-0002", "6 days late, pays about 58 SAR a month on top of his bundle for calls to Bangladesh."],
  ["L-0003", "A better bundle fits and the recharge is due, but she opted out: no call."],
  ["L-0004", "Missed a recharge, but has an open coverage ticket: the care team first, no sales call."],
  ["L-0005", "Recharges like clockwork and the bundle fits: calling could push her away."],
];
const groupName = (k) => { const [l, c] = k.split("·"); return `${label.lang(l)} · ${c}`; };
const sar = (v) => `${Math.round(v)} SAR`;
const pp = (v) => (v > 0 ? "+" : "") + v.toFixed(1);
const DEC = { call: ["Call", "call"], dont_call: ["Don't call", "dont"], keep_testing: ["Keep testing", "test"] };

// ------------------------------------------------------------------------------------------------ how it works
async function overview() {
  $app.innerHTML = `<div class="head"><div><h1>How Wisal works${ar("كيف يعمل وصال")}</h1>
    <p class="sub">One loop for every prepaid line. Live numbers from the synthetic operator below; click a step to open it.</p></div></div>
    <ol class="loop" id="loop">${STEPS.map(([k, en, a, t], i) => `<li data-k="${k}"><span class="n">${i + 1}</span><b>${en}</b><span class="arsub">${a}</span><p>${t}</p><div class="num" id="n-${k}">…</div></li>`).join("")}</ol>
    <p class="loopback">Every answer goes back into step 1: the profile adds what was said, with its source and weight, and never overwrites.</p>
    <h2 style="margin-top:22px">Walk through one line</h2>
    <div class="stage">${STAGE.map(([id, t]) => `<a class="panel" href="#/lines/${id}"><b id="s-${id}">${id}</b><span>${esc(t)}</span></a>`).join("")}</div>`;
  const [d, e] = await Promise.all([api("/api/dashboard"), api("/api/engine")]);
  const L = d.lines, D = d.decisions, C = d.calls, ab = e.experiment.ab.vs_holdout.reason_first;
  const set = (k, html) => { $("n-" + k).innerHTML = html; };
  set("observe", `<b>${L.total.toLocaleString()}</b> lines · <b>${L.missed}</b> missed a recharge · <b>${L.due}</b> due in 3 days`);
  set("decide", `<b>${D.call}</b> to call · <b>${D.dont_call}</b> not · <b>${D.route_to_care}</b> to care`);
  set("ask", `<b>${C.total}</b> calls answered · reason known for <b>${pct(d.reason_known.known, d.reason_known.contacted_drifting)}</b> of drifting lines reached`);
  set("act", `<b>${C.accepted}</b> of ${C.offered} offers accepted · <b>0</b> discounts`);
  set("learn", `<b>${pp(ab.diff_pp)} pts</b> recharge vs never called <span class="muted">(${pp(ab.low_pp)} to ${pp(ab.high_pp)}; break-even +${e.experiment.ab.break_even_pp}) · synthetic</span>`);
  document.querySelectorAll("#loop li").forEach((li) => (li.onclick = () => go(li.dataset.k === "learn" ? "engine" : li.dataset.k === "observe" ? "insights" : "lines", li.dataset.k === "decide" ? { status: "missed" } : {})));
  const names = await Promise.all(STAGE.map(([id]) => api("/api/lines/" + id).catch(() => null)));
  names.forEach((v, i) => { if (v) $("s-" + STAGE[i][0]).innerHTML = `${esc(v.name)} <span class="muted">· ${v.id} · ${esc(label.bundle(v.bundle.id))}</span> ${badge(v.decision)}`; });
}

// ------------------------------------------------------------------------------------------------ one line, five steps
function rail(active) {
  return `<nav class="rail">${STEPS.map(([k, en], i) => `<a href="#step-${k}" class="${k === active ? "on" : ""}"><span>${i + 1}</span>${en}</a>`).join("")}</nav>`;
}

function allowance(b, key) {
  const buys = 28 / b.days;
  return b[key] >= 9999 ? Infinity : b[key] * buys;
}

function meter(lbl, used, cap, unit, note) {
  const inf = cap === Infinity, over = !inf && used > cap;
  const w = inf ? 30 : Math.min(100, (100 * used) / Math.max(cap, used));
  const capW = inf ? 100 : (100 * cap) / Math.max(cap, used);
  return `<div class="meter"><div class="ml">${esc(lbl)}</div><div class="mt"><div class="cap" style="width:${capW}%"></div><div class="use ${over ? "over" : ""}" style="width:${w}%"></div></div>
    <div class="mv">${used} ${unit} <span class="muted">${inf ? "of unlimited" : cap === 0 ? "none in the bundle" : "of " + Math.round(cap) + " " + unit}</span>${note ? `<div class="muted small">${note}</div>` : ""}</div></div>`;
}

function costChart(costs) {
  const max = Math.max(...costs.map((c) => c.total));
  return `<div class="costs">${costs.map((c) => `<div class="crow ${c.current ? "cur" : ""} ${c.best ? "best" : ""}">
      <div class="cn">${esc(c.name)} <span class="muted small">${c.price} SAR / ${c.days} d</span>${c.current ? ' <span class="tag">now</span>' : ""}${c.best ? ' <span class="tag best">best fit</span>' : ""}</div>
      <div class="ct"><div class="cb" style="width:${(100 * c.bundle) / max}%" title="bundle ${c.bundle} SAR"></div><div class="cx" style="width:${(100 * c.extra) / max}%" title="outside the bundle ${c.extra} SAR"></div></div>
      <div class="cv">${sar(c.total)}</div></div>`).join("")}
    <p class="muted small">28 days on each bundle at this line's own use: the bundle (solid) plus everything that spills over it at the out-of-bundle rates (striped). Catalogue prices, illustrative.</p></div>`;
}

function beliefPanel(B, st) {
  const group = st.key ? groupName(st.key) : "the nation";
  const rows = B.reasons.map((r) => {
    const own = r.said ? (r.said / (B.evidence_weight + 1)) * 100 : 0;
    const grp = (r.belief * 100) - own;
    return `<div class="brow"><div>${esc(label.reason(r.reason))}</div>
      <div class="bt"><div class="bs" style="width:${own}%"></div><div class="bg" style="width:${grp}%"></div></div>
      <div class="bv">${Math.round(r.belief * 100)}%</div></div>`;
  }).join("");
  return `<p class="sub">${B.from_group_only ? `No call yet: this is what lines like it (<b>${esc(group)}</b>) said. The first answer moves it.`
      : `From <b>${B.evidence_weight.toFixed(2)}</b> calls' worth of answers (older and unclear answers weigh less), pulled toward <b>${esc(group)}</b> by one call's worth.`}</p>
    <div class="beliefs">${rows}</div>
    <p class="legendline"><i class="bs"></i>what this customer said <i class="bg"></i>what the group says</p>
    ${B.conflicts.length ? `<p class="warn">Answers disagree: ${B.conflicts.map((c) => `${esc(label.reason(c.earlier))} (${day(c.earlier_when)}) then ${esc(label.reason(c.later))} (${day(c.later_when)})`).join("; ")}. Both are kept.</p>` : ""}
    ${B.needs_check ? `<p class="warn">${B.needs_check} answer${B.needs_check > 1 ? "s" : ""} marked unclear by the listener: weighed less, waiting for a person to check.</p>` : ""}
    ${B.statements.length ? `<details><summary>Every answer and its weight</summary><table class="tight"><tr><th>Said</th><th>Call</th><th class="n">Age</th><th class="n">Listener</th><th class="n">Weight</th></tr>
      ${B.statements.map((s) => `<tr><td>${esc({ quiet_reason: "Why quiet", likes: "Likes", dislikes: "Dislikes", wants: "Wants" }[s.field])}: ${esc(s.field === "wants" ? label.want(s.value) : s.field === "quiet_reason" ? label.reason(s.value) : label.aspect(s.value))}</td>
        <td><a href="#/calls/${s.call}">${esc(s.call)}</a> · ${day(s.when)}</td><td class="n">${s.age_days} d</td><td class="n ${s.check ? "warn" : ""}">${Math.round(100 * s.confidence)}%</td><td class="n">${s.weight.toFixed(2)}</td></tr>`).join("")}</table>
      <p class="muted small">Weight = listener confidence × ½ every 90 days.</p></details>` : ""}`;
}

async function lineView(id) {
  const v = await api("/api/lines/" + id);
  const r = v.rhythm, u = v.usage, b = v.bundle, st = v.stratum, row = st.row || {};
  const kind = v.due_call || "pre_recharge";
  const late = r.days_to < 0 ? `${-r.days_to} days late` : `due in ${r.days_to} days`;
  const intl = Object.entries(u.intl_by_country);
  $app.innerHTML = `
    <p class="sub"><a href="#/lines?region=${v.region}">Lines</a> / ${esc(label.region(v.region))} / ${v.id}</p>
    <div class="objhead"><div><h1>${esc(v.name)}</h1><p class="sub">${v.id} · ••• ${v.number_tail} · ${esc(v.area)} · ${esc(b.name)} · group <b>${esc(groupName(st.key))}</b></p></div>
      <div>${badge(v.decision)} <span class="pill ${r.status}">${esc(STATUS[r.status][0])} · ${late}</span></div></div>
    <div class="steplayout">${rail("observe")}<div class="stepcol">

    <section class="step" id="step-observe"><h2><span>1</span>Observe <span class="arsub">يرصد</span></h2>
      <div class="grid g2"><div><h3>Recharge rhythm</h3>${timeline(r, v.recharges || [])}
        <p>Recharges every <b>${r.interval} days</b> (${Math.round(100 * r.regularity)}% within 2 days). Expected <b>${day(r.expected)}</b>: <b class="${r.days_to < -2 ? "bad" : ""}">${late}</b>.</p></div>
      <div><h3>Use against the bundle, per 28 days</h3>
        ${meter("Data", u.data_gb, allowance(b, "data_gb"), "GB", u.data_ran_out ? `ran out in ${Math.round(100 * u.data_ran_out)}% of cycles` : "")}
        ${meter("Local minutes", u.local_min, allowance(b, "local_min"), "min")}
        ${meter("International", u.intl_min, allowance(b, "intl_min"), "min", intl.length ? intl.map(([c, m]) => `${esc(label.country(c))} ${m}`).join(", ") : "")}
        <p>Pays <b>${sar(v.cost.total)}</b> a month: ${sar(v.cost.bundle)} bundle + <b class="${v.cost.extra > 10 ? "bad" : ""}">${sar(v.cost.extra)} outside it</b>.</p></div></div>
      ${driftNote(v.drift)}
      <h3>What every bundle would cost this line</h3>${costChart(v.bundle_costs)}
      <p class="muted small">Language: <b>${esc(label.lang(v.lang))}</b> ${v.lang_confirmed ? "confirmed by the customer" : v.lang_guess.basis ? `guessed from calls to ${esc(label.country(v.lang_guess.basis))} (${Math.round(100 * v.lang_guess.share)}% of international minutes)` : "default"}.</p></section>

    <section class="step" id="step-decide"><h2><span>2</span>Decide <span class="arsub">يقرّر</span></h2>
      <ol class="ladder">${v.decision.checks.map((c) => `<li class="${c.passed ? "ok" : "stop"}"><b>${esc(c.rule)}</b><span>${esc(c.detail)}</span><i>${c.passed ? "passes" : "stops here"}</i></li>`).join("")}</ol>
      <p>${badge(v.decision)} <b>${esc(v.decision.reason)}</b></p></section>

    <section class="step" id="step-ask"><h2><span>3</span>Ask <span class="arsub">يسأل</span></h2>
      ${v.can_call ? `<div class="callbar">
        <label>Call<select id="kind">${Object.keys(META.call_kinds).map((k) => `<option value="${k}" ${k === kind ? "selected" : ""}>${label.kind(k)}</option>`).join("")}</select></label>
        <label>in<select id="lang">${Object.keys(META.languages).map((k) => `<option value="${k}" ${k === v.lang ? "selected" : ""}>${label.lang(k)}</option>`).join("")}</select></label>
        <button class="primary" id="go-ai">Call: AI plays the customer</button>
        <button class="secondary" id="go-mic">Call: I'm the customer</button></div><div class="err" id="err"></div>`
        : `<p class="muted">No call: ${esc(v.decision.reason)}</p>`}
      <p class="small">The agent opens by saying it is an AI assistant, why it calls and that the call is recorded. It already knows the rhythm, the use and the bundle, so it asks only <b>why</b>. A second model listens, records each answer against fixed lists, and corrects any invented price or offer.</p>
      ${row.answer_rate ? `<p class="small muted">In this group, ${Math.round(100 * row.answer_rate)}% answer${row.median_minutes ? `; calls last about ${row.median_minutes} min${row.median_minutes_yes ? `, ${row.median_minutes_yes} min when they end in a yes` : ""}` : ""}.</p>` : ""}
      ${v.calls.length ? `<table class="tight"><tr><th>When</th><th>Call</th><th>Language</th><th>Suggested</th><th>Answer</th><th>Summary</th></tr>
        ${v.calls.map((c) => `<tr class="click" data-call="${c.id}"><td>${esc(c.created.replace("T", " ").slice(0, 16))}</td><td>${label.kind(c.kind)}</td><td>${label.lang(c.lang)}</td>
        <td>${esc(c.offer_id ? label.bundle(c.offer_id) : "–")}</td><td class="${RESPONSE[c.offer_response][1]}">${RESPONSE[c.offer_response][0]}</td><td class="rtl">${esc(c.summary_ar)}</td></tr>`).join("")}</table>` : ""}</section>

    <section class="step" id="step-act"><h2><span>4</span>Act <span class="arsub">يعالج</span></h2>
      <p class="big"><b>${esc(label.action(v.action.action))}</b>${v.action.action === "bundle" ? ": " + esc(v.action.name) : ""}</p>
      <p>${esc(v.action.text)}</p>
      ${v.offer_bundle ? `<div class="compare"><div><span class="muted">Now</span><b>${sar(v.offer.current_cost.total)}</b><span class="muted">a month</span></div><div>→</div>
        <div><span class="muted">${esc(v.offer_bundle.name)}</span><b class="good">${sar(v.offer.new_cost.total)}</b><span class="muted">catalogue price</span></div></div>` : ""}
      <p class="small muted">${v.last_quiet_reason ? `Picked for the reason given on a call: <b>${esc(label.reason(v.last_quiet_reason))}</b>.` : "No reason given yet. Mid-call, a reason changes the pick: travel → Pause 30, coverage → the care team, money → Pause 30, a cheaper fit → that bundle."}
        The server picks; the voice model only says it. No discount exists in the system.</p>
      ${v.paused_until ? `<p class="good">Paused until ${day(v.paused_until)}.</p>` : ""}${v.pending_bundle ? `<p class="good">Switches to ${esc(label.bundle(v.pending_bundle))} at the next recharge.</p>` : ""}
      ${v.open_issue ? `<p class="warn">Open ${esc(v.open_issue.type)} issue since ${day(v.open_issue.opened)}: with the care team.</p>` : ""}</section>

    <section class="step" id="step-learn"><h2><span>5</span>Learn and measure <span class="arsub">يتعلّم ويقيس</span></h2>
      <div class="grid g2"><div><h3>Why this line went quiet: what we believe</h3>${beliefPanel(v.beliefs, st)}</div>
      <div><h3>Its group: ${esc(groupName(st.key))}</h3>${row.lines ? `<dl class="kv">
        <dt>Lines</dt><dd>${row.lines} <span class="muted">(${Math.round(100 * row.drift_share)}% drifting)</span></dd>
        <dt>Top reasons heard</dt><dd>${row.top_reasons.map((t) => `${esc(label.reason(t.reason))} ${Math.round(100 * t.share)}%`).join(", ") || "–"}</dd>
        <dt>Offers accepted</dt><dd>${row.accept !== null ? `${Math.round(100 * row.accept)}% <span class="muted">(own ${row.accept_raw !== null ? Math.round(100 * row.accept_raw) + "%" : "–"} on ${row.offered} offers, pulled toward the nation)</span>` : "–"}</dd>
        <dt>Does calling help here?</dt><dd>${row.uplift ? `${pp(row.uplift.shrunk_pp)} pts <span class="tag ${DEC[row.uplift.decision][1]}">${DEC[row.uplift.decision][0]}</span> <span class="muted small">synthetic test</span>` : "–"}</dd></dl>` : `<p class="muted">Group too small to show.</p>`}
        <p class="small"><a href="#/engine">Open the engine: every group, the experiments and campaigns →</a></p></div></div>
      <details style="margin-top:10px"><summary>Every fact on the profile and how we know it</summary><table class="tight"><tr><th>Fact</th><th>Value</th><th>How we know</th><th>From</th></tr>
        ${v.facts.map((f) => `<tr><td>${esc(f.fact)}</td><td>${esc(f.value)}</td><td><span class="src ${f.source}">${{ observed: "Observed", guessed: "Guessed", customer_stated: "Customer-stated" }[f.source]}</span></td>
        <td class="muted small">${f.call ? `<a href="#/calls/${f.call}">${esc(f.call)}</a> · ${day(f.when)}` : esc(f.basis)}</td></tr>`).join("")}</table></details></section>
    </div></div>`;
  document.querySelectorAll("[data-call]").forEach((x) => (x.onclick = () => go("calls/" + x.dataset.call)));
  const links = [...document.querySelectorAll(".rail a")];
  const io = new IntersectionObserver((ents) => ents.forEach((en) => { if (en.isIntersecting) links.forEach((a) => a.classList.toggle("on", a.getAttribute("href") === "#" + en.target.id)); }), { rootMargin: "-30% 0px -60% 0px" });
  document.querySelectorAll(".step").forEach((s) => io.observe(s));
  links.forEach((a) => (a.onclick = (e) => { e.preventDefault(); document.querySelector(a.getAttribute("href")).scrollIntoView({ behavior: "smooth" }); }));
  const start = async (demo) => {
    document.querySelectorAll("#go-mic,#go-ai").forEach((x) => (x.disabled = true));
    $("err").textContent = "";
    try {
      const out = await api("/api/calls", { method: "POST", body: JSON.stringify({ line_id: v.id, kind: $("kind").value, lang: $("lang").value, demo }) });
      sessionStorage.setItem("join:" + out.call.id, JSON.stringify(out.join));
      go("calls/" + out.call.id);
    } catch (e) { $("err").textContent = e.message; document.querySelectorAll("#go-mic,#go-ai").forEach((x) => (x.disabled = false)); }
  };
  if (v.can_call) { $("go-mic").onclick = () => start(false); $("go-ai").onclick = () => start(true); }
}

// ------------------------------------------------------------------------------------------------ the engine
function ciRow(name, x, be) {
  const lo = -10, hi = 20, X = (t) => (100 * (t - lo)) / (hi - lo);
  return `<div class="cirow"><div class="cil">${esc(name)}</div><div class="cit">
    ${[-10, -5, 0, 5, 10, 15, 20].map((t) => `<i class="tk ${t === 0 ? "z" : ""}" style="left:${X(t)}%"><span>${t > 0 ? "+" : ""}${t}</span></i>`).join("")}
    <i class="be" style="left:${X(be)}%"></i><i class="wh" style="left:${X(Math.max(lo, x.low_pp))}%;width:${X(Math.min(hi, x.high_pp)) - X(Math.max(lo, x.low_pp))}%"></i><i class="pt" style="left:${X(x.diff_pp)}%"></i></div>
    <div class="civ"><b>${pp(x.diff_pp)}</b> pts <span class="muted small">${pp(x.low_pp)} to ${pp(x.high_pp)}</span></div></div>`;
}

const SCRIPT = { reason_first: "Ask why first", offer_first: "Offer first", holdout: "Never called" };
const CAMP = { name: "missed-recharge", status: ["missed"], langs: [], cadence: null, use_uplift: true, use_bandit: true };

async function engineView() {
  const e = await api("/api/engine");
  const X = e.experiment, ab = X.ab, S = e.strata, bd = X.bandit;
  $app.innerHTML = `<div class="head"><div><h1>The engine${ar("المحرّك")}</h1>
    <p class="sub">What the engine learns across all lines: groups, experiments, and the campaigns they drive.</p></div></div>
    <div class="planted">Experiments below are synthetic, with planted effects, sized like a 3-month pilot (${X.n.toLocaleString()} lines). They show the method, not a result.</div>

    <section class="panel"><h2>1. Which call works? Two scripts against a group never called</h2>
      <p class="sub">Lines that missed a recharge were split at random. Outcome: ${esc(ab.outcome)}. Every assigned line counts, answered or not.</p>
      <div class="arms">${["holdout", "reason_first", "offer_first"].map((a) => `<div><span class="muted">${SCRIPT[a]}</span><b>${(100 * ab.arms[a].rate).toFixed(1)}%</b><span class="muted small">${ab.arms[a].paid.toLocaleString()} of ${ab.arms[a].n.toLocaleString()} recharged${a !== "holdout" ? ` · calls ${ab.vs_holdout[a].median_minutes} min` : ""}</span></div>`).join("")}</div>
      ${ciRow("Ask why first", ab.vs_holdout.reason_first, ab.break_even_pp)}${ciRow("Offer first", ab.vs_holdout.offer_first, ab.break_even_pp)}
      <p class="small"><span class="belegend"></span> break-even +${ab.break_even_pp} pts (SAR 2.25 a call / SAR 70 a saved customer, team model). Asking why first clears it; offering first does not, and its calls are shorter.</p></section>

    <div class="grid g2" style="margin-top:14px">
    <section class="panel"><h2>2. Where does calling help? Uplift by group</h2>
      <p class="sub">Recharge gain from calling, per group. Small groups are pulled toward the overall gain by how noisy they are, so one lucky group cannot steer the campaign.</p>
      <table class="tight"><tr><th>Group</th><th class="n">Lines</th><th class="n">Own data</th><th class="n">Pulled in</th><th class="n">Trust in own</th><th>Decision</th></tr>
      ${X.uplift.map((r) => `<tr><td>${esc(groupName(r.group))}</td><td class="n">${(r.called + r.holdout).toLocaleString()}</td><td class="n">${pp(r.raw_pp)} <span class="muted small">±${(1.96 * r.se_pp).toFixed(1)}</span></td>
        <td class="n"><b>${pp(r.shrunk_pp)}</b></td><td class="n"><span class="wbar"><i style="width:${100 * r.own_weight}%"></i></span>${Math.round(100 * r.own_weight)}%</td><td><span class="tag ${DEC[r.decision][1]}">${DEC[r.decision][0]}</span></td></tr>`).join("")}</table>
      <p class="small muted">Call where the pulled-in gain clears break-even; don't call where it is below zero (the call pushes these customers away); otherwise keep testing.</p></section>

    <section class="panel"><h2>3. Move calls toward what works</h2>
      <p class="sub">Thompson sampling: the chance each script is the better one sets its share of the next calls. Each script keeps at least ${Math.round(100 * bd.explore_floor)}% of the called lines so an unlucky one can come back; the never-called group keeps its share so the effect stays measurable.</p>
      ${Object.entries(bd.next_share).map(([a, s]) => `<div class="meter"><div class="ml">${SCRIPT[a]}</div><div class="mt"><div class="use" style="width:${100 * s}%"></div></div><div class="mv">${Math.round(100 * s)}% <span class="muted small">${a in bd.p_best ? `best in ${Math.round(100 * bd.p_best[a])}% of draws` : "fixed"}</span></div></div>`).join("")}
      <div class="callout"><b>${X.sample_size.per_arm.toLocaleString()} lines per arm</b> are needed to see a break-even effect (+${X.sample_size.effect_pp} pts on a ${Math.round(100 * X.sample_size.base_rate)}% base): ${esc(X.sample_size.why)}. A pilot is sized from this, before it starts; we do not peek and stop early.</div></section>
    </div>

    <section class="panel" style="margin-top:14px"><h2>4. Groups of lines</h2>
      <p class="sub">Call language × how often the line recharges. Never nationality. Groups under 3 lines are hidden${S.hidden ? ` (${S.hidden} hidden)` : ""}. National acceptance: ${Math.round(100 * S.national.accept)}%.</p>
      <table class="tight"><tr><th>Group</th><th class="n">Lines</th><th class="n">Drifting</th><th class="n">Answer</th><th>Top reasons heard</th><th class="n">Accepts (own → pulled)</th><th class="n">Call min (yes)</th><th>Calling</th></tr>
      ${S.rows.map((r) => `<tr><td>${esc(groupName(r.group))}</td><td class="n">${r.lines}</td><td class="n">${Math.round(100 * r.drift_share)}%</td><td class="n">${r.answer_rate ? Math.round(100 * r.answer_rate) + "%" : "–"}</td>
        <td class="small">${r.top_reasons.map((t) => `${esc(label.reason(t.reason))} ${Math.round(100 * t.share)}%`).join(", ") || "–"}</td>
        <td class="n">${r.accept_raw !== null ? `${Math.round(100 * r.accept_raw)}% → <b>${Math.round(100 * r.accept)}%</b>` : "–"}</td>
        <td class="n">${r.median_minutes ?? "–"} <span class="muted">(${r.median_minutes_yes ?? "–"})</span></td>
        <td>${r.uplift ? `<span class="tag ${DEC[r.uplift.decision][1]}">${DEC[r.uplift.decision][0]}</span>` : "–"}</td></tr>`).join("")}</table></section>

    <section class="panel" style="margin-top:14px"><h2>5. Plan a campaign</h2>
      <p class="sub">Pick who to reach. Every line still passes the contact rules; the never-called group stays out; scripts are split by the bandit; groups a call hurts can be skipped.</p>
      <div class="campform" id="camp"></div><div id="plan"></div></section>

    <section class="panel" style="margin-top:14px"><h2>Every constant and why</h2>
      <table class="tight"><tr><th>Constant</th><th>Value</th><th>Why</th></tr>${e.constants.map((c) => `<tr><td>${esc(c.name)}</td><td>${esc(c.value)}</td><td class="muted">${esc(c.why)}</td></tr>`).join("")}</table></section>`;
  drawCampaign();
}

function drawCampaign() {
  const chip = (on, k, t) => `<button class="${on ? "on" : ""}" data-k="${k}">${t}</button>`;
  $("camp").innerHTML = `<div><span class="muted small">Lines that</span><div class="chips" id="c-status">${chip(CAMP.status.includes("missed"), "missed", "missed a recharge")}${chip(CAMP.status.includes("due"), "due", "are due in 3 days")}</div></div>
    <div><span class="muted small">Call language</span><div class="chips" id="c-langs">${Object.keys(META.languages).map((k) => chip(CAMP.langs.includes(k), k, label.lang(k))).join("")}</div></div>
    <div><span class="muted small">Recharges</span><div class="chips" id="c-cad">${chip(!CAMP.cadence, "", "any")}${chip(CAMP.cadence === "monthly", "monthly", "monthly")}${chip(CAMP.cadence === "weekly", "weekly", "weekly")}</div></div>
    <div><span class="muted small">Engine</span><div class="chips" id="c-eng">${chip(CAMP.use_uplift, "use_uplift", "skip groups a call hurts")}${chip(CAMP.use_bandit, "use_bandit", "split scripts by the bandit")}</div></div>`;
  const tog = (arr, k) => (arr.includes(k) ? arr.filter((x) => x !== k) : [...arr, k]);
  $("c-status").onclick = (ev) => { const k = ev.target.dataset.k; if (k) { CAMP.status = tog(CAMP.status, k); drawCampaign(); } };
  $("c-langs").onclick = (ev) => { const k = ev.target.dataset.k; if (k) { CAMP.langs = tog(CAMP.langs, k); drawCampaign(); } };
  $("c-cad").onclick = (ev) => { const k = ev.target.dataset.k; if (k !== undefined) { CAMP.cadence = k || null; drawCampaign(); } };
  $("c-eng").onclick = (ev) => { const k = ev.target.dataset.k; if (k) { CAMP[k] = !CAMP[k]; drawCampaign(); } };
  api("/api/engine/campaign", { method: "POST", body: JSON.stringify(CAMP) }).then((p) => {
    const A = p.arms;
    $("plan").innerHTML = `<div class="arms" style="margin-top:12px">
      <div><span class="muted">Lines matched</span><b>${p.matched}</b><span class="muted small">before the contact rules</span></div>
      <div><span class="muted">Calls to make</span><b>${p.calls}</b><span class="muted small">${A.reason_first || 0} ask why first · ${A.offer_first || 0} offer first · ${A.holdout || 0} never called</span></div>
      <div><span class="muted">Call cost (upper bound)</span><b>${p.cost_sar.toLocaleString()} SAR</b><span class="muted small">${p.saves_to_break_even} saved customers pay for it (SAR ${p.save_value_sar} each)</span></div></div>
      <table class="tight"><tr><th>Why each matched line is or is not called</th><th class="n">Lines</th></tr>
      ${p.decisions.map((d) => `<tr><td>${badge(d)} ${esc(label.creason(d.code))}</td><td class="n">${d.n}</td></tr>`).join("")}
      ${p.skipped_by_uplift ? `<tr><td><span class="tag dont">Don't call</span> of those to call, skipped: their group is hurt by calls, ${p.skip_groups.map((g) => esc(groupName(g))).join(", ")}</td><td class="n">${p.skipped_by_uplift}</td></tr>` : ""}</table>`;
  });
}


// Early drift signs (backend/profile.py drift): the 3.1 brief's "recharging less" and "using another SIM more".
function driftNote(d) {
  if (!d || !d.signs.length) return `<p class="muted small">Early drift signs: none in the latest cycle.</p>`;
  const say = {
    recharging_less: `recharged ${d.gap_growth} days later than usual last time`,
    using_less: `used ${Math.round(100 * d.use_drop)}% less in the latest cycle`,
    second_sim: `calls out ${Math.round(100 * d.out_drop)}% less while still answering calls: maybe another SIM`,
  };
  return `<p><b class="bad">Early drift signs:</b> ${d.signs.map((k) => esc(say[k])).join("; ")}.</p>`;
}
