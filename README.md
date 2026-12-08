<div align="center">

# Wisal &nbsp;وصال

**AI voice calls that keep prepaid customers, without discounts.**

Wisal spots a prepaid line that is drifting away, works out why from its usage, and, only when the data can't tell,
calls the customer in their own language. It then offers a fix the operator already sells, at its normal price.

![Python](https://img.shields.io/badge/Python-3-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-backend-009688?logo=fastapi&logoColor=white)
![LiveKit](https://img.shields.io/badge/LiveKit-WebRTC%20calls-1F1F1F)
![Gemini](https://img.shields.io/badge/Gemini%20Live-voice-4285F4?logo=googlegemini&logoColor=white)
![Tests](https://img.shields.io/badge/tests-118%20passing-2ea44f)
![Telethon 2026](https://img.shields.io/badge/Telethon%202026-Track%203%20·%20Customer%20loyalty-8A2BE2)

**Arabic (Najdi) · Urdu · Bengali · Hindi · Tagalog · English**

![How Wisal works](docs/screenshots/how-it-works.png)

</div>

---

## The problem

Prepaid lines rarely churn loudly. They go quiet first: a recharge comes late, then not at all. To the operator, two
late recharges look the same, but the reasons behind them aren't:

- **Imran** is going home for a month. He needs to pause his line and keep his number.
- **Rahim** pays 88 SAR a month, mostly for calls home, and a friend's SIM is cheaper. He needs a bundle with calls
  home.

A discount fixes neither. Operators don't know *why* a line went quiet, so they can't pick the right fix.

## What Wisal does

One loop for every prepaid line:

```mermaid
flowchart LR
    A["1 · Observe<br/>recharge rhythm,<br/>usage, calls abroad"] --> B["2 · Decide<br/>call, don't call,<br/>or route to care"]
    B --> C["3 · Ask<br/>AI call in the<br/>customer's language"]
    C --> D["4 · Act<br/>server picks one fix<br/>from the catalogue"]
    D --> E["5 · Learn & measure<br/>profile updates;<br/>never-called group"]
    E -. every answer feeds back .-> A
```

| Step | What happens |
|---|---|
| **Observe** | Builds a living profile per line: recharge rhythm and expected date, use against the bundle, international minutes by country, and what every bundle would cost this line over 28 days. |
| **Decide** | Checks every contact rule before any call: consent, opt-out, comparison group, open service issue, paused line, recent contact, history, and whether a call would help at all. |
| **Ask** | A Gemini Live voice agent calls in the customer's language. It says up front that it's an AI assistant and that the call is recorded. It asks one question at a time and listens. |
| **Act** | **The server picks the action, never the voice model**: a better-fitting bundle, Pause 30 for travellers, a referral to the care team, or nothing. The system has no discounts. |
| **Learn** | Every answer is added to the profile with its source and weight. A never-called comparison group measures whether calling actually helps. |

## Highlights

### A profile for every line
Recharge rhythm, use against the bundle, and the 28-day cost of every bundle in the catalogue for this line's own
usage. Every fact is labelled *observed*, *guessed* or *customer-stated*.

![Line profile](docs/screenshots/line.png)

### The engine: does calling help, and where?
Two call scripts against a group that is never called, with 95% intervals and a break-even line. Each group's uplift
is pulled toward the overall gain (empirical Bayes), Thompson sampling moves calls toward what works, and a
sample-size planner shows how many lines a pilot needs. *The experiments run on synthetic data with planted effects,
and the page says so.*

![Engine](docs/screenshots/engine.png)

### What customers tell us
A live dashboard of contact decisions, why lines go quiet, which actions were offered and accepted, demand for
bundles nobody sells, AI cost per call, and a touchable Saudi region map. It shows the number of discounts offered,
which is always zero.

![Customers dashboard](docs/screenshots/customers.png)

### Test calls: fake customers that sound real
Run the real agent against an AI customer, or play the customer yourself on the mic. Change everything: who the
customer is, their mood, likes, dislikes, why they stopped recharging, how they answer the offer, their voice and the
background noise. Each preset checks what the call recorded.

- **The ring and pickup:** the phone rings, the customer picks up with "hello", and the agent waits for it to end.
- **Phone sound:** both voices go out at 8 kHz, like a phone line, with street, café or office noise behind the customer.
- **Real speech:** the customer gets facts, not a script, and talks the way people do. They let the agent finish
  and hang up after the goodbyes.
- **Reverse role-play:** `scripts/be_the_agent.py` flips it: **you** are the caller and the AI is the customer.

![Test calls](docs/screenshots/test-calls.png)

### Guardrails on every sentence
A second model (Gemini Flash) listens to the whole call. It records likes, dislikes, wants and reasons against fixed
lists, translates each line to Arabic, and **corrects the agent live** if it invents a bundle, price, discount or
pause term, or asks for a PIN, OTP, card or ID.

### Call logs you can audit
Every call writes a row to a CSV (60 columns: outcome, offer, talk-over, dead air, reply speed and more), a full
JSON with the transcript and timeline, and a stereo recording, with the customer on the left and the agent on the
right.

## Architecture

```mermaid
flowchart LR
    UI["Browser console<br/>(vanilla JS)"] -- "/api/*" --> BE["Backend<br/>FastAPI + SQLite"]
    BE -- "dispatch" --> AG["Voice agent<br/>LiveKit Agents"]
    UI <-- "WebRTC audio" --> LK(("LiveKit room"))
    AG <--> LK
    SIM["Simulated customer<br/>(test calls)"] <--> LK
    AG -- "talks" --> GL["Gemini Live"]
    AG -- "listens, guards,<br/>translates" --> GF["Gemini Flash"]
    AG -- "/internal/* writes" --> BE
```

| Layer | Tech |
|---|---|
| Backend & API | FastAPI, Uvicorn, SQLite, Pydantic |
| Voice | LiveKit Agents (WebRTC), Gemini Live on Vertex AI |
| Listener & guard | Gemini 2.5 Flash |
| Console | Vanilla JS, SVG charts, LiveKit browser client |
| Map | geoBoundaries SAU ADM1 (OpenStreetMap data) |

## Quick start

The console works **without any credentials**: dashboard, lines, profiles and the engine all run on the built-in
synthetic world. Only live calls need LiveKit and Google Cloud.

```bash
git clone https://github.com/SulaimanAlluhaib/wisal.git
cd wisal
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                 # Windows: copy .env.example .env

python -m backend.main               # console + API → http://127.0.0.1:8810
```

To make calls, fill in LiveKit and Google Cloud in `.env`, then start the agent in a second terminal:

```bash
python -m agent.worker start         # the voice agent; the light in the top-right turns green
python -m scripts.demo_call imran_ur # a full call with an AI customer, printed with its checks
python -m scripts.demo_call all      # every test preset, with a pass/fail table
```

`POST /api/admin/reset` rebuilds the synthetic world. `TODAY=2026-12-08` (the default) fixes the date, so every
number reproduces.

## Try the demo

Open **How it works**, then walk through the five stage lines:

| Line | Customer | What Wisal decides |
|---|---|---|
| L-0001 | **Imran**, Urdu, 6 days late | Calls. He's home in Pakistan for a month, so the server picks **Pause 30** (keep the number, 10 SAR). |
| L-0002 | **Rahim**, Bengali, 6 days late | Calls. He pays ~58 SAR a month outside his bundle for calls home, so the server picks **Home Talk 40**. |
| L-0003 | **Mariam** | **Doesn't call.** A better bundle fits, but she opted out. |
| L-0004 | **Bikash** | **Routes to care.** He has an open coverage ticket, so no sales call. |
| L-0005 | **Joy** | **Doesn't call.** She recharges like clockwork and her bundle fits, so a call could push her away. |

Then open **Customers** to watch the dashboard update, and **Engine** for the "does calling help?" method.

## Design principles

- **The server decides, the voice model talks.** Bundles and actions come from `backend/profile.py`. The agent may
  only state them, with their exact numbers.
- **No discounts exist in the system.** A bundle is offered at its normal price, and only if it saves ≥5 SAR a month
  or gives what the customer asked for.
- **Ask only when the data can't tell**, and only customers who opted in, between 09:00 and 22:00 Riyadh time.
- **Measure honestly.** About 8% of lines are a comparison group that is never called.
- **No nationality field anywhere.** The language is guessed from the countries a line calls and confirmed in the
  first sentence of the call. Groups are formed by call language, never by origin.
- **One call never overwrites a profile.** Each call adds evidence, with its weight.

## Project structure

```
backend/   FastAPI app, profiles and formulas (profile.py), engine maths (engine.py),
           measurement (measure.py), catalogue, synthetic world (seed.py), call logs
agent/     LiveKit voice agent (worker.py), the listener/guard (watchdog.py),
           fixed lines per language (script.py), simulated customer (customer.py)
shared/    settings, domain types, Gemini client, test-call scenarios
console/   the web console (index.html, app.js, v3.js), Saudi map data
scripts/   demo_call, be_the_agent, probe_models, export_call_logs, build_map
tests/     118 tests: profiles, API, engine, measurement, agent, call logs, scenarios
```

## Tests

```bash
python -m pytest -q        # no credentials needed
```

## Data and privacy

**Everything is synthetic.** No real customer, phone number or usage record is used, and bundle names and prices are
illustrative. The demo's AI (Vertex AI) and LiveKit run in cloud regions outside Saudi Arabia, on synthetic data
only. A production deployment would keep all data, recordings and AI processing inside the Kingdom.

## Built at Telethon 2026

Wisal was built in Riyadh at **Telethon 2026**, an AI × telecom hackathon on customer experience (Track 3:
Strengthening Customer Loyalty), by **Team T-Ventures**. All code was written at the event.

## Acknowledgements

Built with [FastAPI](https://fastapi.tiangolo.com/), [Uvicorn](https://www.uvicorn.org/),
[Pydantic](https://docs.pydantic.dev/), [HTTPX](https://www.python-httpx.org/),
[LiveKit Agents and client](https://livekit.io/) (Apache-2.0),
[google-genai](https://github.com/googleapis/python-genai) (Apache-2.0) and [pytest](https://pytest.org/).
Region outlines: [geoBoundaries](https://www.geoboundaries.org/), from OpenStreetMap data (ODbL 1.0, attribution
shown on the map).
