# Wisal وصال

> **Final version for Telethon 2026 (pitch 8 Dec): this is it.** Start the app (see Run), open http://127.0.0.1:8810:
> "How it works" first, then a line (Rahim, L-0002), then "Engine". What is new in v3 is right below.

Telethon 2026, team T-Ventures. Written at the event, from 6 Dec 2026.

Wisal builds a usage profile for every prepaid line from its recharge rhythm, bundle use and calling pattern.
A few days before the expected recharge, an AI voice call in the customer's own language asks what they like
and dislike about their bundle and suggests a better fit **from the existing catalogue, at its normal price**.
After a missed recharge, a second call asks what changed. Every answer updates the line's profile and the
dashboard: likes and dislikes by bundle, city and call language, why lines go quiet, suggestions offered,
accepted and kept, and demand for bundles nobody sells.

**Everything is synthetic.** No real customer, number or usage record is used. Bundle names and prices are illustrative.

Wisal is a **living profile per prepaid line** (the profiler). The AI voice call is the profiler's sensor: it learns
what the data cannot see (the reason a line went quiet, what the customer needs, the language they confirm), and
**the server picks the action**, never the voice model.

## Hosting

The demo's AI (Gemini on Vertex AI) and LiveKit run in cloud regions **outside KSA**, on synthetic data only. The
production deployment keeps all data, recordings and AI processing **inside Saudi Arabia**. The console says so in
a footer on every page.

## What's new in v3: the engine

The console is now a guided product in five steps: **Observe, Decide, Ask, Act, Learn and measure**.

- **How it works** (`#/`): the loop with live numbers, and the five stage lines as walk-throughs.
- **A line** (`#/lines/L-0001`): one page in the same five steps. Observe shows the recharge rhythm, use against the
  bundle's allowance, international minutes by country, and what every bundle would cost this line over 28 days.
  Decide shows each contact rule passing or stopping. Learn shows the weighted beliefs (what the customer said against
  what the group says), conflicts, unclear answers and each answer's weight.
- **Engine** (`#/engine`): two scripts against a never-called group with 95% intervals and break-even, uplift per
  group pulled toward the overall gain (empirical Bayes), the Thompson-sampling split with a 10% floor, the sample
  size, the groups (call language x recharge cadence, never nationality), a campaign planner, and every constant
  with its reason. The experiments are **synthetic with planted effects** and the page says so.
- **Customers** (`#/insights`): the v2 dashboard with the map.

The maths is in `backend/engine.py` (constants with their derivations at the top) and pinned by `tests/test_engine.py`.
API: `GET /api/engine`, `POST /api/engine/campaign`. The v2 line page is kept in `console/app.js` as `lineViewV2`.

## What's new in v2

- **The opening discloses** that an AI assistant is calling, why, and that the call is recorded, in all six
  languages (`agent/script.py` HELLO + RECORDED; Urdu, Bengali, Hindi and Tagalog still need a native speaker's read).
- **Actions beyond bundles** (`backend/catalog.py` ACTIONS, `backend/profile.py` `next_action`): Pause 30 (Virgin
  Mobile KSA's published terms: SAR 10 for 30 days, renewable once more for SAR 10, at most 3 times a year, plan
  resumes after), refer to the care team (coverage/service, no sales), a better bundle, or nothing to offer (unmet
  demand recorded). Travel mid-call → the agent is told the pause; coverage → the care team. Never a discount; the
  listener corrects an invented pause price or term like an invented bundle.
- **A contact decision before any call** (`profile.contact_decision`): call / don't call / route to care, with a
  reason and evidence: consent, opt-out, comparison group, open service issue, pause, contacted in the last 14 days,
  fewer than 3 recharges, and a settled line whose bundle already fits is not called. Shown in Lines (badge and
  filter) and on each profile ("Why we call / why not"); the backend refuses any call it does not allow.
- **"Did calling help?"** (`backend/measure.py`): a mature synthetic cohort (598 called, 122 never-called comparison,
  random assignment, outcome: paid recharge within 60 days, every assigned line counted, answered or not). Wilson per
  arm and the Newcombe hybrid score interval for the difference, written out and checked against Newcombe (1998).
  Break-even reference at +3.2 points (`BREAK_EVEN_PP` = SAR 2.25 per call / SAR 70 per saved customer, team model; calls only). **The effect is planted to show the method; it
  is not a result.**
- **Dashboard, every metric**: lines / drifting / due / lapsed, contact decisions by reason, reason-known share,
  why lines go quiet, actions offered and accepted by type ("discounts offered: 0"), unmet demand, guard
  corrections, estimated AI cost per call (minutes × SAR 0.75, `AI_COST_SAR_PER_MIN`), language confirmed vs
  guessed. Any language / region / bundle / city group with fewer than 3 lines or calls is hidden.
- **Profile provenance**: every fact is labelled observed (recharge and usage data), guessed (the language guess)
  or customer-stated (with the call it came from).
- **New stage lines** (below); `TODAY` is fixed to 2026-12-08 so dates reproduce, and the backend reseeds a
  database built by an older seed version on startup.

## Run

```powershell
python -m venv $HOME\.venvs\wisal                        # keep the venv outside synced folders
$HOME\.venvs\wisal\Scripts\python -m pip install -r requirements-dev.txt
copy .env.example .env                                   # fill in LiveKit + Google Cloud
$HOME\.venvs\wisal\Scripts\python -m backend.main        # console + API on http://127.0.0.1:8810
$HOME\.venvs\wisal\Scripts\python -m agent.worker start  # the voice agent (second terminal)
$HOME\.venvs\wisal\Scripts\python -m pytest -q           # tests, no credentials needed
$HOME\.venvs\wisal\Scripts\python -m scripts.probe_models ur bn   # Google side: text model + live voice per language
$HOME\.venvs\wisal\Scripts\python -m scripts.demo_call L-0001 ur  # a full call with the AI customer, printed
```

The console works without credentials (dashboard, lines, profiles). Calls need LiveKit and Google Cloud.
The ready light in the top-right turns green when the agent worker is up.
`POST /api/admin/reset` rebuilds the synthetic world.

Port **8810** (another local project uses 8800); the agent worker's own health port is **8091** (8081 is taken by
another local worker). Never run two agent workers with the same `LIVEKIT_AGENT_NAME`:
LiveKit splits calls between them.

## The stage demo

All dates are fixed by `TODAY=2026-12-08` (the default; set it in `.env`), so every number below reproduces.
`POST /api/admin/reset` rebuilds the world between takes: a finished call counts as a contact, and the 14-day rule
then stops a second call to the same line.

1. **Lines → Missed → Imran (L-0001).** Profile: recharged every 28, 29 and 27 days, now **6 days past** his
   expected recharge. Calls Pakistan a little, Flex 30 fits (about 8 SAR a month on top). Language: Urdu, *guessed*
   from calls to Pakistan. **Why we call:** missed a recharge. **What the server would offer:** nothing yet.
2. **Call: AI plays the customer** (or a judge talks, in Urdu). The agent opens: AI assistant, the call is
   recorded, why it calls. Imran says he is home in Pakistan for a month and wants to keep his number. The listener
   records *travel*; the server picks **Pause 30** (10 SAR for 30 days, renewable once, max 3 a year, plan resumes
   after) and tells the agent. The agent offers exactly that; he asks the price and accepts.
3. **Dashboard** updates within seconds: actions by type (one more pause), reasons, reason-known share.
4. **Rahim (L-0002)**, Bengali, same rhythm, also 6 days late. He calls Bangladesh about 165 minutes a cycle and
   pays ~58 SAR on top of Flex 30. On the call: calls home cost too much. The server's pick is **Home Talk 40**
   (40 SAR, normal price, saves ~48 SAR a month). He asks one question and accepts.
5. **The contact decision** (Lines, filter "Contact decision"): **Mariam (L-0003)** has a better bundle and is due,
   but opted out: *don't call*. **Bikash (L-0004)** missed a recharge but has an open coverage ticket: *route to
   care*, no sales call. **Joy (L-0005)** recharges like clockwork and her bundle fits: *don't call*, calling may
   push a settled customer away.
6. **Dashboard → "Did calling help?"**: the method on a mature synthetic cohort (planted effect, labelled as such).

## Practice: you are the caller, the AI is the customer

Same AI customers as the test calls, but **you** play the agent: good for rehearsing, or for letting a mentor try
the conversation. Needs the backend and the agent worker running (the AI customer runs inside the worker). Use
headphones.

```bash
python -m scripts.be_the_agent              # Arabic: Majed, a student whose data runs out
python -m scripts.be_the_agent imran_ur     # any preset; list them with --list
```

A page opens (`/static/be-agent.html`) with your cue card: the opening to say (AI disclosure, recording, why you
call), the questions, the one offer from the system with its exact numbers, and the closing. Press «Start the
call», allow the microphone; the customer picks up and says «ألو». The conversation shows live on the page and in
the console. Hang up with «إنهاء المكالمة». It is a test call: it changes no line and no dashboard number.

## Arabic: Najdi, and talking over each other (7 Dec)

- Arabic calls get a Najdi guide in the prompt (`agent/script.py` NAJDI: words to use and to avoid), Najdi fixed
  lines, and the operator's name in Arabic (فيرجن موبايل).
- `PREFIX_PADDING_MS` 500 (was 300): a listening «إيه» no longer stops the agent mid-sentence and makes it start
  again. At 800 a short «إيه» answer went unheard; the agent now asks again after 9 s of real quiet, counted from
  when the customer stops talking (`STALL_NUDGE_S`), and answers them if they spoke last.
- The agent may not describe what the customer's current bundle includes (it once invented free social apps).

## Test calls (fake calls)

**Test calls** in the console (`#/test`) runs the real agent against an AI customer, or against you on the mic.
Pick one of ten presets or start blank, then change anything:

- **Customer:** who they are, mood, likes, dislikes, wants, why they stopped recharging, their answer to the
  suggestion, and their voice.
- **Sound:** the phone rings, they say "hello" first, phone-line sound, and background noise.
- **Agent:** voice, operator name, bundle to suggest, and extra instructions.

"Show the prompts" prints both prompts without calling. Presets check the stored record when the call ends. A
test call changes no line and no dashboard number unless "Count it" is ticked.

From the shell: `python -m scripts.demo_call imran_ur`, or `... all` to run every preset with pass/fail.

How a fake call is made to sound real:

- The customer is given facts, not lines to recite, plus rules for everyday speech.
- The phone rings, then the customer picks up with "hello". The agent's ears stay closed until that "hello" ends.
- Both voices go out at 8 kHz, like a phone line, with background noise on its own track.
- The customer waits for the agent's pauses to end and hangs up after the goodbyes.

## How it works

```
browser console (vanilla JS)
   │  /api/*                               LiveKit room (WebRTC audio)
   ▼                                          ▲             ▲
backend/  FastAPI + SQLite ──dispatch──► agent/worker.py   agent/customer.py (simulated customer)
   ▲  /internal/* (Bearer SERVICE_TOKEN)      │  Gemini Live talks (no tools)
   └──────────── watchdog writes ─────────────┘  Gemini Flash listens, records, guards, translates
```

| File | Role |
|---|---|
| `backend/profile.py` | **All formulas**: recharge rhythm, expected date, usage, language guess, 28-day cost, best fit, learning, next action, contact decision |
| `backend/catalog.py` | The bundle catalogue (illustrative) and the ACTIONS list (Pause 30, care, bundle, none) |
| `backend/measure.py` | "Did calling help?": Wilson / Newcombe interval, the synthetic cohort, break-even and AI cost constants |
| `backend/seed.py` | The synthetic world: 1,200 lines in all 13 regions, ~500 earlier calls, the five stage lines, the cohort |
| `scripts/build_map.py` | Builds `console/data/saudi.json` (region outlines as SVG paths) from geoBoundaries |
| `backend/service.py` | API responses, contact rules, applying what the agent records, the dashboard |
| `agent/script.py` | Fixed lines per language and the agent's instructions |
| `agent/watchdog.py` | The listener: records likes/dislikes/wants/reasons against fixed lists, guards the agent, translates |
| `agent/worker.py` | The call session with bounded rescues (first word, stalls, placeholders, closing) |
| `agent/customer.py` | The simulated customer for the recorded demo and test calls |

Design rules:
- **The server picks the bundle**, not the voice model: the cheapest 28-day total (price plus everything that
  spills over) among bundles that also give what the customer asked for. Offered only if it saves ≥5 SAR a
  month or gives something they asked for. No discounts exist in the system.
- **The server picks the action** too (`next_action`): Pause 30 for travel (or money, within the yearly limit), the
  care team for coverage/service, a bundle only where it fits, nothing for "forgot". The agent may state only these,
  with exactly these numbers.
- **The listener guards every agent sentence**: an invented bundle, price, discount or pause term, or a request for
  a PIN, OTP, card or ID, is corrected on the call (at most twice).
- **Contact rules** are checked before every call (`contact_decision`): consent on record, not opted out, not in the
  comparison group, no open service issue (route to care), not paused, no contact in 14 days, 3+ recharges, a call
  that would help, and 09:00–22:00 Riyadh time. A customer who asks not to be called is marked opted out.
- **The opening says who is calling**: an AI assistant, why, and that the call is recorded.
- **A comparison group** (~8% of lines) is never called, so the effect of calling can be measured.
- **Language** is guessed from the most-called country and confirmed (or changed) in the first sentence of the
  call. The dashboard groups by the language of the call; there is no nationality field anywhere.
- One call never overwrites the profile: each call adds counts.

## To check before the stage
- The Urdu, Bengali, Hindi and Tagalog lines in `agent/script.py` and `agent/customer.py` need a native speaker's read.
- Test `ur-PK` and `bn-BD` on the live model in the first hour; if a code is refused, change it in `shared/domain.py`.

## Open-source libraries (for disclosure)

| Library | Licence | Use |
|---|---|---|
| FastAPI, Starlette | MIT | API |
| Uvicorn | BSD-3-Clause | Server |
| Pydantic, pydantic-settings | MIT | Settings |
| HTTPX | BSD-3-Clause | Agent → backend |
| livekit-api, livekit-agents, livekit-plugins-google, livekit-plugins-noise-cancellation | Apache-2.0 | Calls |
| livekit-client (browser, `console/vendor/`) | Apache-2.0 | Browser call |
| geoBoundaries SAU ADM1 (OpenStreetMap data), `console/data/saudi.json` | ODbL 1.0, attribution shown on the map | Region map |
| google-genai | Apache-2.0 | Gemini on Vertex AI |
| pytest | MIT | Tests |

Services: LiveKit Cloud (rooms, noise cancellation), Google Vertex AI (Gemini Live, Gemini 2.5 Flash).
Check `livekit-plugins-noise-cancellation`'s terms against the event rules before submission.

## Call log

Every call writes its log when it ends, inside the app (never committed: `logs/` is in `.gitignore`):

| File | What |
|---|---|
| `logs/calls.csv` | one row per call, 60 columns: customer, language, answered, likes, dislikes, wants, why they stopped, offer, answer, each problem count (talk-over, cut-off, dead air, slow reply, wrong offer, went silent, repeated, errors, failed checks), talk time, words, reply speed, the voice settings used, the code commit. Opens in Excel (Arabic shows). |
| `logs/calls/<day>/<call id>.json` | everything about one call: the above, the customer and agent setup, expected vs got, each problem at its second, corrections, errors, the transcript with Arabic translation and what was learned per line, every raw event |
| `logs/recordings/<call id>.ogg` | stereo recording: customer left, agent right |

Talking and talk-over are measured from the recording. The voice model's own "customer is speaking" signal fires
when the agent starts its reply, so calls without a recording are marked "estimated". Calls are also archived in
the database before a reset wipes them. `python -m scripts.export_call_logs` rewrites every log file.
The console's **Call log** page shows the same table, with each call's timeline and recording.
