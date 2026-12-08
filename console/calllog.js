// Call log: every call in one wide table (what was said, what was learned, what went wrong), and one call's
// timeline with its recording. Measured by backend/calllog.py from the turns and events the agent saves.
// Uses the helpers in app.js ($app, api, esc, label, RESPONSE, go, every); loaded before it, called after.
"use strict";

const LOG = { rows: [], filter: "all", mode: "all", q: "" };
const HEALTH = { clean: ["Clean", "good"], issues: ["Issues", "warn"], broken: ["Broken", "bad"] };
const PCOLS = [["talk_over", "Talk-over"], ["cut_off", "Cut-off"], ["dead_air", "Dead air"], ["slow_reply", "Slow reply"],
  ["correction", "Wrong offer"], ["nudge", "Went silent"], ["repeated", "Repeated"], ["error", "Errors"], ["test_failed", "Test failed"]];
const mmss = (s) => `${Math.floor((s || 0) / 60)}:${String(Math.round(s || 0) % 60).padStart(2, "0")}`;
const list = (xs, f) => (xs && xs.length ? xs.map(f).join(", ") : "–");
const when = (iso) => (iso ? new Date(iso).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "–");
const yes = (v) => (v === true ? '<span class="good">Yes</span>' : v === false ? '<span class="bad">No</span>' : '<span class="muted">–</span>');
const num = (n) => (n ? `<b class="${n > 2 ? "bad" : "warn"}">${n}</b>` : '<span class="muted">0</span>');

async function logList() {
  $app.innerHTML = `<div class="head"><div><h1>Call log</h1>
      <p class="sub">Every call, test or real, with what the customer said and what went wrong. Kept across resets. Click a row for its timeline and recording.</p></div></div>
    <div class="grid g5" id="logstats"></div>
    <div class="logbar"><div class="tabs" id="logf"></div><div class="tabs" id="logm"></div>
      <input id="logq" type="search" placeholder="Search a name, call id, preset…" value="${esc(LOG.q)}"></div>
    <div class="panel logwrap"><div id="logtable" class="muted">Loading…</div></div>`;
  $("logq").oninput = (e) => { LOG.q = e.target.value; drawLog(); };
  every(4000, async () => { LOG.rows = (await api("/api/calllog")).calls; drawLog(); });
}

function drawLog() {
  const R = LOG.rows, q = LOG.q.trim().toLowerCase();
  const rows = R.filter((r) => (LOG.filter === "all" || r.health === LOG.filter)
    && (LOG.mode === "all" || (LOG.mode === "test" ? r.test : !r.test))
    && (!q || [r.id, r.who, r.test, r.lang, r.line_id].join(" ").toLowerCase().includes(q)));
  const ended = R.filter((r) => r.status === "ended"), sum = (k) => R.reduce((a, r) => a + ((r.counts || {})[k] || 0), 0);
  $("logstats").innerHTML = [
    [R.length, "Calls logged", `${ended.length} ended`],
    [ended.length ? Math.round((100 * ended.filter((r) => r.health === "clean").length) / ended.length) + "%" : "–", "Clean calls", "no problem found"],
    [sum("talk_over"), "Talk-overs", "both voices at once"],
    [ended.filter((r) => r.response === "accepted").length, "Accepted an offer", `of ${ended.filter((r) => r.offered).length} offered`],
    [ended.length ? mmss(ended.reduce((a, r) => a + r.duration_s, 0) / ended.length) : "–", "Average length", "per call"],
  ].map(([v, l, of]) => `<div class="panel stat"><b>${v}</b><span class="lbl">${l}</span><div class="of">${of}</div></div>`).join("");
  $("logf").innerHTML = ["all", "clean", "issues", "broken"].map((k) => `<button class="${LOG.filter === k ? "on" : ""}" data-f="${k}">${k === "all" ? "All" : HEALTH[k][0]} · ${k === "all" ? R.length : R.filter((r) => r.health === k).length}</button>`).join("");
  $("logm").innerHTML = [["all", "Test and real"], ["test", "Tests"], ["real", "Real"]].map(([k, l]) => `<button class="${LOG.mode === k ? "on" : ""}" data-m="${k}">${l}</button>`).join("");
  $("logf").onclick = (e) => { if (e.target.dataset.f) { LOG.filter = e.target.dataset.f; drawLog(); } };
  $("logm").onclick = (e) => { if (e.target.dataset.m) { LOG.mode = e.target.dataset.m; drawLog(); } };
  if (!rows.length) { $("logtable").innerHTML = `<p class="muted">No calls${R.length ? " match" : " yet. Run one from Test calls"}.</p>`; return; }
  $("logtable").innerHTML = `<table class="logt"><thead><tr>
      <th>Health</th><th>When</th><th>Call</th><th>Customer</th><th>Language</th><th>Type</th><th>Test</th><th class="n">Length</th>
      <th>Answered</th><th>Language OK</th><th>Likes</th><th>Dislikes</th><th>Wants</th><th>Why they stopped</th>
      <th>Offered</th><th>Answer</th><th class="n">Offer updates</th>
      ${PCOLS.map(([, l]) => `<th class="n">${l}</th>`).join("")}<th>Ended by</th><th>Recording</th><th>Summary (Arabic)</th></tr></thead><tbody>
    ${rows.map((r) => r.error ? `<tr><td><span class="hb bad">Broken</span></td><td>${when(r.created)}</td><td>${esc(r.id)}</td><td colspan="30" class="bad">Could not read this call: ${esc(r.error)}</td></tr>` : `<tr data-id="${esc(r.id)}">
      <td><span class="hb ${HEALTH[r.health][1]}">${HEALTH[r.health][0]}${r.problems_total ? " · " + r.problems_total : ""}</span></td>
      <td class="nw">${when(r.created)}</td><td class="nw mono">${esc(r.id)}</td><td class="nw">${esc(r.who || "–")}</td>
      <td>${esc(label.lang(r.lang))}</td><td class="nw">${esc(label.kind(r.kind))}</td>
      <td class="nw">${r.test ? `<span class="testtag">${esc(typeof r.test === "string" ? r.test : "custom")}${r.mode === "agent" ? " · you" : ""}</span>` : '<span class="muted">real</span>'}</td>
      <td class="n">${r.status === "ended" ? mmss(r.duration_s) : '<span class="warn">live</span>'}</td>
      <td>${yes(r.answered)}</td><td>${yes(r.language_confirmed)}</td>
      <td>${list(r.likes, label.aspect)}</td><td>${list(r.dislikes, label.aspect)}</td>
      <td>${list(r.wants, label.want)}${r.want_countries.length ? ` <span class="muted">(${r.want_countries.map(label.country).join(", ")})</span>` : ""}</td>
      <td>${r.quiet_reason ? esc(label.reason(r.quiet_reason)) : "–"}${r.opt_out ? ' <span class="bad">· asked not to be called</span>' : ""}</td>
      <td class="nw">${r.offered ? esc(label.bundle(r.offered)) : "–"}</td>
      <td class="nw ${(RESPONSE[r.response] || ["", "muted"])[1]}">${(RESPONSE[r.response] || [r.response])[0]}</td>
      <td class="n">${r.offer_updates || '<span class="muted">0</span>'}</td>
      ${PCOLS.map(([k]) => `<td class="n">${num((r.counts || {})[k])}</td>`).join("")}
      <td class="nw">${esc(r.ended_label)}</td><td class="nw">${r.audio ? "▶ Yes · exact" : '<span class="muted">No · estimated</span>'}</td>
      <td class="rtl sum">${esc(r.summary_ar || "–")}</td></tr>`).join("")}</tbody></table>`;
  $("logtable").querySelectorAll("tr[data-id]").forEach((tr) => { tr.onclick = () => go("log/" + tr.dataset.id); });
}

async function logView(id) {
  const d = await api("/api/calllog/" + id);
  const len = Math.max(d.duration_s, ...d.agent.map((s) => s[1]), ...d.person.map((s) => s[1]), 1);
  const x = (s) => `${Math.max(0, Math.min(100, (100 * s) / len))}%`;
  const lane = (spans, cls) => spans.map(([a, b]) => `<i class="${cls}" style="left:${x(a)};width:calc(${x(b)} - ${x(a)})"></i>`).join("");
  const ticks = []; for (let s = 0; s <= len; s += len > 150 ? 30 : 15) ticks.push(`<span style="left:${x(s)}">${mmss(s)}</span>`);
  const fact = (k, v) => `<dt>${k}</dt><dd>${v}</dd>`;
  $app.innerHTML = `<p class="sub"><a href="#/log">← Call log</a></p>
    <div class="head"><div><h1>${esc(d.who || "Call")} · ${esc(label.lang(d.lang))} · ${mmss(d.duration_s)}</h1>
      <p class="sub"><span class="hb ${HEALTH[d.health][1]}">${HEALTH[d.health][0]}</span> ${esc(d.id)} · ${when(d.created)} · ${esc(d.ended_label)}${d.test ? ` · test <b>${esc(typeof d.test === "string" ? d.test : "custom")}</b>` : ""}</p></div>
      <div class="actions"><a class="secondary btnlink" href="#/calls/${esc(d.id)}">Open the call page</a></div></div>
    <div class="panel"><h2>Timeline ${d.audio ? "· click anywhere to play from there" : "· no recording for this call"}</h2>
      <p class="muted small">${d.spans_source === "recording" ? "Measured from the recording: exact." : "No recording: measured from the voice model's own signals, which can show talk-over that was not there. Trust the transcript and the recording more."}</p>
      <div class="tlx" id="tlx"><div class="lanes">
        <div class="ln"><b>Agent</b><div class="tr">${lane(d.agent, "a")}</div></div>
        <div class="ln"><b>${esc(d.who || "Customer")}</b><div class="tr">${lane(d.person, "p")}</div></div>
        <div class="ln pr"><b>Problems</b><div class="tr">${d.problems.map((p, i) => `<i class="pm ${p.severity}" data-i="${i}" style="left:${x(p.t)}" title="${esc(p.label + " · " + p.text)}"></i>`).join("")}
          ${d.marks.filter((m) => m.type.startsWith("watchdog.offer") || m.type.startsWith("watchdog.action")).map((m) => `<i class="mk" style="left:${x(m.s)}" title="Better offer briefed">★</i>`).join("")}</div></div>
      </div><div class="ticks">${ticks.join("")}</div><div class="head-line" id="playhead" hidden></div></div>
      ${d.audio ? `<audio id="aud" controls preload="auto" src="/api/calls/${esc(d.id)}/audio"></audio><p class="muted small">Stereo: the customer is on the left ear, the agent on the right.</p>` : ""}
    </div>
    <div class="call" style="margin-top:14px"><div>
      <div class="panel"><h2>Problems found · ${d.problems.length}</h2>${d.problems.length ? `<ul class="probs">${d.problems.map((p, i) =>
        `<li data-i="${i}" class="${p.severity}"><span class="t">${mmss(p.t)}</span><b>${esc(p.label)}</b> ${esc(p.text)}</li>`).join("")}</ul>` : '<p class="good">None. Both sides took turns cleanly.</p>'}</div>
      <div class="panel" style="margin-top:14px"><h2>Conversation</h2><div class="turns">${d.turns.map((t) =>
        `<div class="turn ${t.who}" data-s="${t.s}"><div class="who">${mmss(t.s)} · ${t.who === "agent" ? "Agent" : esc(d.who || "Customer")}</div><div class="txt" dir="auto">${esc(t.text)}</div></div>`).join("") || '<p class="muted">Nothing was said.</p>'}</div></div>
    </div><div><div class="panel"><h2>What happened</h2><dl class="kv">
      ${fact("Answered", yes(d.answered))}${fact("Language confirmed", yes(d.language_confirmed))}
      ${fact("Type", esc(label.kind(d.kind)))}${fact("Likes", list(d.likes, label.aspect))}${fact("Dislikes", list(d.dislikes, label.aspect))}
      ${fact("Wants", list(d.wants, label.want))}${fact("Why they stopped", d.quiet_reason ? esc(label.reason(d.quiet_reason)) : "–")}
      ${fact("Offered", d.offered ? esc(label.bundle(d.offered)) : "–")}${fact("Answer", `<span class="${(RESPONSE[d.response] || ["", ""])[1]}">${(RESPONSE[d.response] || [d.response])[0]}</span>`)}
      ${fact("Better offer mid-call", d.offer_updates ? "Yes" : "No")}${fact("Mood", esc(d.mood || "–"))}${fact("Opt-out", d.opt_out ? '<span class="bad">Asked not to be called</span>' : "No")}
      ${fact("Turns", `agent ${d.agent_turns} · customer ${d.person_turns}`)}${fact("Talking time", `agent ${mmss(d.talk_s.agent)} · customer ${mmss(d.talk_s.person)}`)}
      ${fact("Ended by", esc(d.ended_label))}</dl>
      ${d.summary_ar ? `<p class="rtl" style="margin-top:10px">${esc(d.summary_ar)}</p>` : ""}</div></div></div>`;
  const aud = $("aud"), tlx = $("tlx"), ph = $("playhead");
  const play = (s) => { if (!aud) return; aud.currentTime = Math.max(0, s - d.audio_offset_s - 1); aud.play().catch(() => {}); };
  tlx.onclick = (e) => { const tr = tlx.querySelector(".tr").getBoundingClientRect(); play(((e.clientX - tr.left) / tr.width) * len); };
  document.querySelectorAll(".probs li, .pm").forEach((el) => { el.onclick = (e) => { e.stopPropagation(); play(d.problems[el.dataset.i].t); }; });
  document.querySelectorAll(".turn[data-s]").forEach((el) => { el.onclick = () => play(+el.dataset.s); });
  if (aud) aud.ontimeupdate = () => {
    const tr = tlx.querySelector(".tr"), f = Math.min(1, Math.max(0, (aud.currentTime + d.audio_offset_s) / len));
    ph.hidden = false; ph.style.left = `${tr.offsetLeft + f * tr.offsetWidth}px`;
  };
}
