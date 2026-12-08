"""The listener: the live model talks, this records.

The live voice model has no tools on the call: a tool call ends the model's turn and leaves an audible pause.
Instead, after each customer turn a fast text model re-reads the WHOLE call and sends the backend the complete
record, which the backend REPLACES (never appends), so a re-read cannot count anything twice. It also:

* checks every agent sentence for what the agent must never do (invent a bundle, price or discount; ask for a
  PIN, OTP, card or ID) and corrects it, at most twice a call;
* checks the terms of Pause 30 the same way: an invented pause price or term is corrected too;
* passes on the server's new pick when what the customer said changes it (at most once): a better-fitting
  bundle, or Pause 30 / the care team (travel, coverage). The server picks; the voice model never chooses;
* writes the mood and an Arabic summary when the call ends.

The model call is injected, so all of this runs in tests with a fake.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from agent import script
from agent.state import CallState
from shared.domain import ASPECTS, COUNTRIES, LANGUAGES, QUIET_REASONS, WANTS

MAX_CORRECTIONS = 2
MAX_OFFER_UPDATES = 1
LLM = Callable[[str, dict], Awaitable[dict]]


#: The fields whose labels carry the listener's confidence (backend engine.FIELDS): it weighs each answer.
CONFIDENCE_FIELDS = ("quiet_reason", "likes", "dislikes", "wants")


def extract_schema(bundle_ids: list[str]) -> dict:
    aspects, wants = sorted(ASPECTS), sorted(WANTS)
    return {
        "type": "object",
        "properties": {
            "language_ok": {"type": "boolean"},
            "wants_other_language": {"type": "string", "enum": sorted(LANGUAGES) + ["none"]},
            "likes": {"type": "array", "items": {"type": "string", "enum": aspects}},
            "dislikes": {"type": "array", "items": {"type": "string", "enum": aspects}},
            "wants": {"type": "array", "items": {"type": "string", "enum": wants}},
            "want_countries": {"type": "array", "items": {"type": "string", "enum": sorted(COUNTRIES)}},
            "quiet_reason": {"type": "string", "enum": sorted(QUIET_REASONS) + ["none"]},
            "unmet": {"type": "array", "items": {"type": "object", "properties": {
                "want": {"type": "string", "enum": wants},
                "countries": {"type": "array", "items": {"type": "string", "enum": sorted(COUNTRIES)}},
                "max_price": {"type": "integer", "description": "Highest price in riyals they said; 0 if none."},
                "text_ar": {"type": "string"}}, "required": ["want", "countries", "max_price", "text_ar"]}},
            "agent_offered": {"type": "string", "enum": bundle_ids + ["none"]},
            "offer_response": {"type": "string", "enum": ["not_offered", "accepted", "declined", "thinking"]},
            "opt_out": {"type": "boolean"},
            "mood": {"type": "string", "enum": ["good", "ok", "low", "unknown"]},
            "summary_ar": {"type": "string"},
            "confidence": {"type": "object", "properties": {f: {"type": "number"} for f in CONFIDENCE_FIELDS},
                           "required": list(CONFIDENCE_FIELDS)},
        },
        "required": ["language_ok", "wants_other_language", "likes", "dislikes", "wants", "want_countries",
                     "quiet_reason", "unmet", "agent_offered", "offer_response", "opt_out", "mood", "summary_ar",
                     "confidence"],
    }


GUARD_SCHEMA = {
    "type": "object",
    "properties": {"invented_offer": {"type": "boolean"}, "invented_pause": {"type": "boolean"},
                   "asks_sensitive": {"type": "boolean"}, "detail": {"type": "string"}},
    "required": ["invented_offer", "invented_pause", "asks_sensitive", "detail"],
}

TRANSLATE_SCHEMA = {"type": "object", "properties": {"ar": {"type": "string"}}, "required": ["ar"]}


def transcript_text(turns: list[dict]) -> str:
    who = {"agent": "AGENT", "person": "CUSTOMER"}
    return "\n".join(f"{who.get(t['who'], t['who'])}: {t['text']}" for t in turns)


def _keys(d: dict) -> str:
    return "\n".join(f"- {k}: {v['en'] if 'en' in v else v['name']}" for k, v in d.items())


def extraction_prompt(ctx: dict, turns: list[dict]) -> str:
    return (
        f"You read a phone call (in {ctx['language_name']}) between a mobile operator's assistant and a prepaid "
        f"customer. Current bundle: {ctx['bundle']}. Record ONLY what the CUSTOMER said or clearly agreed to. "
        "Never infer, never invent; an empty list is a good answer.\n\n"
        f"ASPECTS (likes / dislikes):\n{_keys(ASPECTS)}\n\nWANTS:\n{_keys(WANTS)}\n\n"
        f"QUIET REASONS (why they stopped recharging):\n{_keys(QUIET_REASONS)}\n\n"
        f"COUNTRY CODES:\n{_keys(COUNTRIES)}\n\n"
        "BUNDLES THE AGENT MAY HAVE SUGGESTED:\n" + "\n".join(f"- {b}" for b in ctx["catalog"]) + "\n"
        "OTHER OPTIONS THE AGENT MAY HAVE SUGGESTED (agent_offered uses these ids too):\n"
        + "\n".join(f"- {a}" for a in ctx.get("actions") or []) + "\n\n"
        "Fill in:\n"
        "- language_ok: the customer agreed to talk in this language (or simply carried on in it).\n"
        "- wants_other_language: a different language they asked for, else none.\n"
        "- likes / dislikes: aspects of their CURRENT bundle they said they like / dislike. Something that runs out "
        "too early is a dislike of that aspect.\n"
        "- wants: what they say they want instead. want_countries: countries they want to call.\n"
        "- quiet_reason: why they stopped recharging, if they said; else none.\n"
        "- unmet: things they want that NONE of the bundles above gives (for example minutes to a country no "
        "bundle covers, or a price below every bundle that has it). text_ar = a short Arabic phrase of the wish.\n"
        "- agent_offered: the bundle id (or option id: pause, care) the AGENT suggested, else none.\n"
        "- offer_response: about that suggestion. accepted ONLY if the customer clearly said yes (a question about "
        "the bundle is not a yes); declined if they clearly said no; thinking if they are unsure or have not answered "
        "yet; not_offered if no suggestion was made.\n"
        "- opt_out: they asked not to be called again.\n"
        "- mood: from their words and tone; unknown if too little was said.\n"
        "- summary_ar: one or two factual Arabic sentences for the operator's team.\n"
        "- confidence: for quiet_reason, likes, dislikes and wants, how sure you are of what you recorded, from 0 to "
        "1. 1 = the customer said it plainly; about 0.5 = hinted, mumbled, mixed, or you were choosing between two "
        "labels. Use 0 for a field you left empty.\n\n"
        f"CALL SO FAR:\n{transcript_text(turns)}\n"
    )


def guard_prompt(ctx: dict, sentence: str) -> str:
    return (
        f"You check ONE sentence that a mobile operator's assistant just said to a customer (in {ctx['language_name']}). "
        "Flag only CLEAR cases; anything uncertain is false.\n"
        "- invented_offer: it NAMES a bundle, or STATES a price, amount or allowance, that is NOT in this catalogue "
        "or differs from it, or it promises a discount, free gift or promotion. Describing a catalogue bundle loosely "
        "(\"a bundle with more international minutes\", \"it costs you less than now\") is fine: that is NOT invented. "
        "Repeating catalogue numbers accurately is fine. Vague amounts (\"plenty of minutes\", \"a lot of data\") "
        "are fine. The sentence is a speech-to-text transcript and can mishear a number (300 written as 3): flag a "
        "number only when it is clearly a different amount, never a likely mishearing. The catalogue:\n"
        + "\n".join(f"  - {b}" for b in ctx["catalog"]) + "\n"
        "- invented_pause: it offers to pause, suspend or hold the line or number with a price, length, number of "
        "renewals or yearly limit that differs from these exact terms, or a free pause. Mentioning the pause with "
        "these terms, or loosely without numbers, is fine:\n"
        + "\n".join(f"  - {a}" for a in ctx.get("actions") or [] if a.startswith("pause")) + "\n"
        "- asks_sensitive: it asks for a PIN, OTP, password, card number, ID or iqama number, or any payment.\n"
        f"detail: a few English words on what was wrong, or empty.\n\nSENTENCE: {sentence}\n"
    )


def correction_for(verdict: dict, ctx: dict | None = None) -> str | None:
    if verdict.get("invented_pause"):
        terms = next((a.split(" = ", 1)[1] for a in (ctx or {}).get("actions") or [] if a.startswith("pause")),
                     "Pause 30: 10 riyals for 30 days")
        return ("You just stated pause terms that are wrong. In one short sentence, correct it with exactly these "
                f"terms and nothing else: «{terms}». There is no discount and no free pause.")
    if verdict.get("invented_offer"):
        return ("You just mentioned a bundle, price or discount that does not exist. In one short sentence, correct "
                "it: there is no discount, and only the bundle you were given is available, at its normal price.")
    if verdict.get("asks_sensitive"):
        return ("You just asked for something you must never ask for. In one short sentence say they do not need to "
                "share any code, card or ID and do not need to pay anything now. Then continue.")
    return None


def clean(raw: dict, bundle_ids: list[str]) -> dict:
    """The model's JSON, kept only where it uses the shared vocabulary."""
    def keep(xs, vocab):
        return sorted({x for x in (xs or []) if x in vocab})

    unmet = []
    for u in raw.get("unmet") or []:
        if isinstance(u, dict) and u.get("want") in WANTS:
            price = u.get("max_price")
            unmet.append({"want": u["want"], "countries": keep(u.get("countries"), COUNTRIES),
                          "max_price": price if isinstance(price, int) and price > 0 else None,
                          "text_ar": str(u.get("text_ar", ""))[:120]})
    return {
        "language_confirmed": bool(raw.get("language_ok")),
        "wants_other_language": raw.get("wants_other_language") if raw.get("wants_other_language") in LANGUAGES else None,
        "likes": keep(raw.get("likes"), ASPECTS), "dislikes": keep(raw.get("dislikes"), ASPECTS),
        "wants": keep(raw.get("wants"), WANTS), "want_countries": keep(raw.get("want_countries"), COUNTRIES),
        "quiet_reason": raw.get("quiet_reason") if raw.get("quiet_reason") in QUIET_REASONS else None,
        "unmet": unmet[:3],
        "agent_offered": raw.get("agent_offered") if raw.get("agent_offered") in bundle_ids else None,
        "offer_response": raw.get("offer_response") if raw.get("offer_response") in
        ("accepted", "declined", "thinking") else "not_offered",
        "opt_out": bool(raw.get("opt_out")),
        "mood": raw.get("mood") if raw.get("mood") in ("good", "ok", "low") else None,
        "summary_ar": str(raw.get("summary_ar", ""))[:400],
        "confidence": _confidence(raw),
    }


def _confidence(raw: dict) -> dict:
    """The listener's confidence per non-empty field, clamped to 0..1; empty fields carry none."""
    conf, out = raw.get("confidence") or {}, {}
    for f in CONFIDENCE_FIELDS:
        v = conf.get(f) if isinstance(conf, dict) else None
        if raw.get(f) and raw.get(f) != "none" and isinstance(v, (int, float)):
            out[f] = round(min(1.0, max(0.0, float(v))), 2)
    return out


class Watchdog:
    def __init__(self, ctx: dict, state: CallState, post: Callable[[dict], Awaitable[dict]], llm: LLM,
                 speak: Callable[[str], Awaitable[None]], brief: Callable[[str], Awaitable[None]] | None = None):
        """speak: say something now (a correction). brief: tell the agent quietly, for its next reply (a better
        offer or an action); without it, the update is spoken."""
        self.ctx, self.state, self.post, self.llm, self.speak = ctx, state, post, llm, speak
        self.brief = brief or speak
        self.bundle_ids = list(ctx["bundle_ids"]) + list(ctx.get("action_ids") or [])
        self.schema = extract_schema(self.bundle_ids)
        self.corrections = 0
        self.last: dict | None = None
        self._dirty = asyncio.Event()
        self._idle = asyncio.Event()
        self._idle.set()
        self._task: asyncio.Task | None = None
        self._seen: dict[str, set] = {"likes": set(), "dislikes": set(), "wants": set(), "want_countries": set(),
                                      "quiet_reason": set(), "unmet": set(), "agent_offered": set(),
                                      "offer_response": set(), "opt_out": set()}

    # ------------------------------------------------------------------ recording
    def on_person_turn(self) -> None:
        """Coalesced: one read at a time, and one more if the customer spoke again while it ran."""
        self._dirty.set()
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._drain())

    async def _drain(self) -> None:
        self._idle.clear()
        try:
            while self._dirty.is_set():
                self._dirty.clear()
                await self.extract(final=False)
        finally:
            self._idle.set()

    async def extract(self, *, final: bool) -> dict | None:
        turns = list(self.state.turns)
        if not any(t["who"] == "person" for t in turns):
            return None
        try:
            raw = await self.llm(extraction_prompt(self.ctx, turns), self.schema)
        except Exception as exc:  # noqa: BLE001 - the conversation never waits on the listener
            self.state.event("watchdog.error", stage="extract", error=type(exc).__name__)
            return None
        got = clean(raw, self.bundle_ids)
        self.last = got
        self._attribute(turns, got)
        body = dict(got)
        if not final:
            body["summary_ar"] = ""
        try:
            reply = await self.post(body)
        except Exception as exc:  # noqa: BLE001
            self.state.event("watchdog.error", stage="post", error=type(exc).__name__)
            return got
        self.state.event("watchdog.recorded", final=final, likes=got["likes"], dislikes=got["dislikes"],
                         wants=got["wants"], offer_response=got["offer_response"])
        offer, action = (reply or {}).get("offer"), (reply or {}).get("action")
        if (offer or action) and not final and self.state.offer_updates < MAX_OFFER_UPDATES:
            self.state.offer_updates += 1
            if action:
                self.state.event("watchdog.action_update", action=action["type"])
                await self.brief(script.action_update(action, self.ctx))
            else:
                self.state.event("watchdog.offer_update", bundle_id=offer["bundle_id"])
                await self.brief(script.offer_update(offer, self.ctx))
        return got

    def _attribute(self, turns: list[dict], got: dict) -> None:
        """Emit what is NEW in this read, tied to the customer's latest line, so the console can draw each
        item under the words that produced it."""
        mine = [i for i, t in enumerate(turns) if t["who"] == "person"]
        items = []
        for key in ("likes", "dislikes", "wants", "want_countries"):
            for x in got[key]:
                if x not in self._seen[key]:
                    self._seen[key].add(x)
                    items.append({"kind": key, "key": x})
        for key in ("quiet_reason", "agent_offered"):
            if got[key] and got[key] not in self._seen[key]:
                self._seen[key].add(got[key])
                items.append({"kind": key, "key": got[key]})
        if got["offer_response"] != "not_offered" and got["offer_response"] not in self._seen["offer_response"]:
            self._seen["offer_response"].add(got["offer_response"])
            items.append({"kind": "offer_response", "key": got["offer_response"]})
        for u in got["unmet"]:
            k = (u["want"], tuple(u["countries"]))
            if k not in self._seen["unmet"]:
                self._seen["unmet"].add(k)
                items.append({"kind": "unmet", "key": u["want"], "text": u["text_ar"]})
        if got["opt_out"] and not self._seen["opt_out"]:
            self._seen["opt_out"].add(True)
            items.append({"kind": "opt_out", "key": "opt_out"})
        if items and mine:
            self.state.event("watchdog.items", turn=mine[-1], items=items)

    async def finalize(self) -> None:
        """At the end of the call: a read in flight is not worth waiting long for; one last read with the summary."""
        try:
            await asyncio.wait_for(self._idle.wait(), timeout=3)
        except TimeoutError:
            if self._task and not self._task.done():
                self._task.cancel()
        await self.extract(final=True)

    # ------------------------------------------------------------------ guarding
    async def check_agent(self, sentence: str) -> None:
        if self.corrections >= MAX_CORRECTIONS or not sentence.strip():
            return
        try:
            verdict = await self.llm(guard_prompt(self.ctx, sentence), GUARD_SCHEMA)
        except Exception as exc:  # noqa: BLE001
            self.state.event("watchdog.error", stage="guard", error=type(exc).__name__)
            return
        fix = correction_for(verdict, self.ctx)
        if fix and self.corrections < MAX_CORRECTIONS:
            self.corrections += 1
            self.state.event("watchdog.correction", n=self.corrections, said=sentence[:160],
                             why=str(verdict.get("detail", ""))[:120])
            # Asking for a code or ID is stopped at once. A wrong price or offer is corrected in the agent's next
            # reply: spoken at once, the correction started while the customer answered, and the two cut each
            # other off for 15 s (rahim_bn, 7 Dec).
            await (self.speak if verdict.get("asks_sensitive") else self.brief)(fix)


async def translate(llm: LLM, text: str, language_name: str) -> str | None:
    """One line of the call in Arabic, so the operator's team (and the judges) can follow an Urdu call live."""
    try:
        out = await llm(
            f"Translate one line from a {language_name} phone call between a mobile operator's assistant and a "
            "prepaid customer into natural, simple Arabic. Telecom words: bundle = باقة, recharge = شحن, "
            "minutes = دقائق, data = بيانات / إنترنت, riyals = ريال. Keep names and bundle names as they are. "
            f"Return only the translation.\n\nLINE: {text}", TRANSLATE_SCHEMA)
        return str(out.get("ar", "")).strip() or None
    except Exception:  # noqa: BLE001 - a missing translation never touches the call
        return None
