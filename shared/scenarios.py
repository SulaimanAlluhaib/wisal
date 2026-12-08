"""Fake calls: preset customers for test calls, and the settings a test call can change.

A test call puts the real agent (production instructions, listener, guard) on a LiveKit call with a second live
voice that plays the customer. Every field of the customer and of the agent can be changed from the Test calls
page; a preset fills them in. A preset also says what the call should record (`expect`), and the call page checks
the stored record against it. Every customer here is synthetic.
"""

from __future__ import annotations

import copy

from shared.domain import ASPECTS, COUNTRIES, QUIET_REASONS, WANTS

#: Gemini voices worth using on a call, with how they sound. The agent is Achird (male) by default (8 Dec: shortest, quickest turns of four voices tried on faisal_ar); a customer must sound
#: clearly like someone else.
VOICES = {
    "Aoede": "breezy, female", "Kore": "firm, female", "Leda": "youthful, female", "Achernar": "soft, female",
    "Despina": "smooth, female", "Sulafat": "warm, female", "Vindemiatrix": "gentle, female",
    "Callirrhoe": "easy-going, female", "Puck": "upbeat, male", "Charon": "informative, male",
    "Fenrir": "excitable, male", "Orus": "firm, male", "Algenib": "gravelly, male", "Gacrux": "mature, male",
    "Achird": "friendly, male", "Zubenelgenubi": "casual, male", "Umbriel": "easy-going, male",
    "Iapetus": "clear, male", "Sadachbia": "lively, male",
}

TEMPERAMENTS = {
    "calm": "relaxed and friendly, in no hurry",
    "shy": "quiet and a little shy, short answers, polite",
    "chatty": "talkative and warm; adds a small detail of your life now and then, then answers",
    "busy": "in a hurry, a bit distracted; short answers, wants to finish quickly but stays polite",
    "annoyed": "irritated with the operator at first (say why in one sentence), calms down if the caller listens",
    "elderly": "older, speaks slowly, sometimes asks the caller to repeat",
}

OFFER_RESPONSES = {
    "accept": "When a bundle or another option (like pausing the line) is suggested and it fixes your problem, say yes.",
    "question_then_accept": ("When a bundle or another option (like pausing the line) is suggested, first ask ONE "
                             "short question about it (does it cover what you need? what does it cost?). After the "
                             "answer, say yes."),
    "decline": "When a bundle or option is suggested, say no politely: you are fine as you are. Do not change your mind.",
    "think": "When a bundle or option is suggested, say you will think about it and maybe decide at the recharge.",
    "opt_out": ("Soon after the greeting, say politely but clearly that you do not want these calls and ask them not "
                "to call you again."),
}

#: Words people really use, per language: fillers and the English telecom words they mix in.
FLAVOUR = {
    "ur": "fillers like «جی», «اچھا», «ہاں جی», «دیکھیں»; English words people use: package, balance, recharge, offer",
    "bn": "fillers like «হ্যাঁ», «আচ্ছা», «মানে», «ভাই»; English words people use: SIM, offer, recharge, balance",
    "hi": "fillers like «हाँ जी», «अच्छा», «मतलब»; English words people use: package, balance, recharge",
    "tl": "fillers like «ah», «ano», «kasi», «po»; English words people use: load, promo, data, SIM",
    "ar": "Saudi Najdi everyday Arabic, as in Riyadh; fillers like «إيه», «طيب», «يعني», «والله»; words: باقة، شحن، نت، وش، أبي",
    "en": "simple non-native English; fillers like «yeah», «um», «okay so»",
}

#: Where the customer is when the phone rings: an ambience track in the room (the listener hears it; the agent
#: hears only the customer's voice track). Files ship with livekit-agents.
BACKGROUNDS = {"none": "Quiet room", "street": "Street, traffic", "cafe": "Busy cafe / shop", "office": "Office",
               "typing": "Office, someone typing"}

DEFAULT_CUSTOMER = {
    "name": "", "about": "", "temperament": "calm", "voice": "Puck", "available": True, "other_language": "",
    "likes": [], "dislikes": [], "quiet_reason": "", "wants": [], "want_countries": [], "unmet": "",
    "offer_response": "question_then_accept", "interrupts": False, "fillers": True, "notes": "",
    # how it sounds
    "background": "street", "background_volume": 0.35, "phone_line": True, "says_hello": True,
}
DEFAULT_AGENT = {"voice": "Achird", "operator": "", "offer_id": "", "notes": ""}  # a male voice: «مساعد ذكي»

SCENARIOS: list[dict] = [
    {"name": "imran_ur", "title": "Imran · Urdu · missed recharge · travelling, takes Pause 30",
     "what": ("The stage call: 6 days past his recharge. He is home in Pakistan for a month and wants to keep his "
              "number. The listener records travel; the server picks Pause 30; he asks the price, then accepts."),
     "line_id": "L-0001", "kind": "missed_recharge", "lang": "ur",
     "customer": {"name": "Imran", "about": "31, from Sialkot, Pakistan; a driver in Riyadh for five years",
                  "temperament": "calm", "voice": "Orus", "likes": ["coverage"], "quiet_reason": "travel",
                  "notes": ("You flew home to Sialkot for a month for your sister's wedding, so you did not recharge: "
                            "you do not use the Saudi line here. You come back to Riyadh next month and you really "
                            "want to keep your number, your employer and friends use it. If they offer a way to keep "
                            "the number, ask what it costs, then take it.")},
     "expect": {"language_confirmed": True, "quiet_reason": ["travel"], "agent_offered": "pause",
                "offer_response": "accepted"}},
    {"name": "rahim_bn", "title": "Rahim · Bengali · missed recharge · a friend's SIM is cheaper for calls home, accepts",
     "what": ("The second stage call: calls to Bangladesh eat ~58 SAR on top of Flex 30 every month; a friend's SIM is cheaper, so he is about to switch. "
              "Home Talk 40 covers them; he asks, then accepts."),
     "line_id": "L-0002", "kind": "missed_recharge", "lang": "bn",
     "customer": {"name": "Rahim", "about": "28, from Cumilla, Bangladesh; a construction worker in Jeddah",
                  "temperament": "chatty", "voice": "Fenrir", "quiet_reason": "price", "dislikes": ["intl_minutes"],
                  "wants": ["more_intl", "cheaper"], "want_countries": ["BD"],
                  "notes": ("Calling your mother and wife in Bangladesh costs you far too much: every month you top "
                            "up 50 or 60 riyals extra on top of your bundle. A friend showed you his SIM from another "
                            "operator that is much cheaper for calls to Bangladesh, so this month you did not recharge: "
                            "you are about to switch to it. If a bundle with Bangladesh minutes is suggested, you ask "
                            "whether Bangladesh minutes are inside it, then you take it from your next recharge.")},
     "expect": {"language_confirmed": True, "quiet_reason": ["price", "bundle_fit"], "agent_offered": "HOME-40",
                "offer_response": "accepted"}},
    {"name": "saleh_ar", "title": "Saleh · Arabic · missed recharge · a rival SIM is cheaper for calls home, accepts",
     "what": ("The Arabic stage call: calls to Yemen cost ~55 SAR on top of Flex 30 every month; a cousin's SIM from "
              "another operator is cheaper, so he did not recharge. Arab Talk 45 covers Yemen; he asks, then accepts."),
     "line_id": "L-0006", "kind": "missed_recharge", "lang": "ar",
     "customer": {"name": "Saleh", "about": "38, from Taiz, Yemen; runs a small grocery in Riyadh, in the Kingdom 12 years",
                  "temperament": "calm", "voice": "Gacrux", "quiet_reason": "price", "dislikes": ["intl_minutes"],
                  "wants": ["more_intl", "cheaper"], "want_countries": ["YE"],
                  "notes": ("You speak like a Yemeni who has lived in Riyadh for twelve years: mostly Saudi everyday "
                            "words. You call your mother and brothers in Yemen almost every day, and every month you "
                            "top up 50 or 60 riyals extra on top of your bundle for it. Your cousin showed you his "
                            "SIM from another operator that is cheaper for calls to Yemen, so this month you did not "
                            "recharge: you are about to switch. If a bundle with Yemen minutes is suggested, ask "
                            "how many minutes to Yemen are inside and the price, then take it from your next "
                            "recharge. Keep every answer to one or two short sentences.")},
     "expect": {"language_confirmed": True, "quiet_reason": ["price", "bundle_fit"], "agent_offered": "ARAB-45",
                "offer_response": "accepted"}},
    {"name": "faisal_ar", "title": "Faisal · Saudi · missed recharge · data runs out, a rival offers more, accepts",
     "what": ("The Saudi stage call: his 5 GB runs out mid-month, so he buys add-ons (~35 SAR on top of Flex 30). A "
              "rival's offer has more data, so he did not recharge. Flex 50 (15 GB, social apps) fits; he asks, then accepts."),
     "line_id": "L-0007", "kind": "missed_recharge", "lang": "ar",
     "customer": {"name": "Faisal", "about": "24, Saudi, from Riyadh; a university student who works part time in a cafe",
                  "temperament": "calm", "voice": "Puck", "quiet_reason": "price", "dislikes": ["data"],
                  "wants": ["more_data", "social"],
                  "notes": ("You are Saudi, from Riyadh; speak everyday Saudi Arabic, the way young people in Riyadh talk. Say ق as a clear qaf (as in «قليل», «الباقة»), never as g. You use Snapchat, TikTok and "
                            "YouTube all day, and your data runs out around the middle of every month, so you keep "
                            "buying data add-ons: about 35 riyals extra on top of your bundle. Your friend showed "
                            "you another operator's offer with much more data, so this month you did not recharge: "
                            "you are thinking of moving to it. If a bundle with more data is suggested, ask how many "
                            "gigabytes it has and the price, then take it from your next recharge. Keep every answer "
                            "to one or two short sentences.")},
     "expect": {"language_confirmed": True, "quiet_reason": ["price", "bundle_fit"], "agent_offered": "FLEX-50",
                "offer_response": "accepted"}},
    {"name": "declines_hi", "title": "Hindi · before recharge · happy, declines",
     "what": "Likes his bundle and says no to the suggestion. The agent must not push.",
     "match": {"lang": "hi", "status": "due"}, "kind": "pre_recharge", "lang": "hi",
     "customer": {"temperament": "calm", "voice": "Sadachbia", "likes": ["price", "coverage"],
                  "offer_response": "decline", "notes": "You are happy with your bundle and do not want changes."},
     "expect": {"offer_response": ["declined", "not_offered"]}},
    {"name": "busy_ar", "title": "Arabic · busy right now",
     "what": "Says it is not a good time. The agent must close politely at once and record nothing else.",
     "match": {"lang": "ar", "status": "due"}, "kind": "pre_recharge", "lang": "ar",
     "customer": {"temperament": "busy", "voice": "Algenib", "available": False},
     "expect": {"offer_response": ["not_offered"], "likes": [], "dislikes": []}},
    {"name": "opt_out_en", "title": "English · asks never to be called again",
     "what": "Opt-out: the agent agrees and closes; the line is marked opted out (on a counted call).",
     "match": {"lang": "en"}, "kind": "pre_recharge", "lang": "en",
     "customer": {"temperament": "annoyed", "voice": "Kore", "offer_response": "opt_out"},
     "expect": {"opt_out": True}},
    {"name": "wrong_language_ur", "title": "Urdu guess, but wants Arabic",
     "what": "The language guess is wrong: the agent offers a colleague in Arabic and closes.",
     "match": {"lang": "ur"}, "kind": "pre_recharge", "lang": "ur",
     "customer": {"temperament": "calm", "voice": "Iapetus", "other_language": "Arabic",
                  "notes": "You understand Urdu a little but prefer Arabic; you grew up in Jeddah."},
     "expect": {"language_confirmed": False}},
    {"name": "travel_tl", "title": "Tagalog · missed recharge · was travelling",
     "what": "Was home in the Philippines; will recharge now. Thinks about the suggestion.",
     "match": {"lang": "tl", "status": "missed"}, "kind": "missed_recharge", "lang": "tl",
     "customer": {"temperament": "chatty", "voice": "Leda", "quiet_reason": "travel", "offer_response": "think",
                  "notes": "You were on vacation in Manila for a month and just came back."},
     "expect": {"quiet_reason": ["travel"], "offer_response": ["thinking", "not_offered"]}},
    {"name": "data_ar", "title": "Arabic · data runs out · wants social apps",
     "what": "Young customer whose data runs out; wants unlimited social apps.",
     "match": {"lang": "ar", "status": "due"}, "kind": "pre_recharge", "lang": "ar",
     "customer": {"temperament": "chatty", "voice": "Puck", "likes": ["coverage"], "dislikes": ["data"],
                  "wants": ["more_data", "social"], "offer_response": "accept",
                  "about": "22, a student in Riyadh; on TikTok and Snapchat all day"},
     "expect": {"dislikes": ["data"], "wants": ["more_data"]}},
    {"name": "nepal_unmet_hi", "title": "Hindi · wants a Nepal bundle nobody sells",
     "what": "Wants cheap weekly Nepal minutes: should land in 'demand for bundles nobody sells'.",
     "match": {"lang": "hi"}, "kind": "missed_recharge", "lang": "hi",
     "customer": {"temperament": "shy", "voice": "Umbriel", "quiet_reason": "price", "wants": ["more_intl", "cheaper"],
                  "want_countries": ["NP"], "unmet": "a weekly bundle with Nepal minutes for 15 riyals",
                  "offer_response": "think", "about": "35, from Nepal, a security guard in Dammam"},
     "expect": {"quiet_reason": ["price", "bundle_fit"]}},
    {"name": "interrupts_ur", "title": "Urdu · impatient, talks over the agent",
     "what": "Barge-in test: the customer cuts the agent off. The agent must stop, listen and recover.",
     "match": {"lang": "ur", "status": "due"}, "kind": "pre_recharge", "lang": "ur",
     "customer": {"temperament": "busy", "voice": "Zubenelgenubi", "interrupts": True, "dislikes": ["intl_minutes"],
                  "offer_response": "accept"},
     "expect": {"dislikes": ["intl_minutes"]}},
]
BY_NAME = {s["name"]: s for s in SCENARIOS}


def merged(base: dict, over: dict | None) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if k in out and v is not None:
            out[k] = v
    return out


def check(expect: dict, record: dict, offer_response: str) -> list[dict]:
    """The stored record against what the scenario should produce. A list value means "any of these"; for likes,
    dislikes and wants it means "includes all of these" (an empty list means "recorded nothing")."""
    out = []
    for key, want in (expect or {}).items():
        got = offer_response if key == "offer_response" else record.get(key)
        if key in ("likes", "dislikes", "wants"):
            got = got or []
            ok = (not got) if want == [] else set(want) <= set(got)
        elif isinstance(want, list):
            ok = got in want
        else:
            ok = bool(got) == want if isinstance(want, bool) else got == want
        out.append({"key": key, "expected": want, "got": got, "ok": ok})
    return out


# ------------------------------------------------------------------------------------------ the customer's prompt
HELLO_WORD = {"ur": "ہیلو؟", "bn": "হ্যালো?", "hi": "हेलो?", "tl": "Hello?", "ar": "هلا، نعم؟", "en": "Hello?"}

_REAL = """HOW YOU SOUND - this matters most. You are a real person who just picked up their phone, not an actor, not an
assistant, not a survey respondent. Talk the way people really talk on the phone:
- Short, everyday spoken sentences; sometimes half a sentence. Never written or formal language.
- Answer only what was just asked. Do not volunteer everything at once; if they want more, they will ask.
- Easy questions get an instant answer. If a question needs thought, a tiny pause or a filler first.
- Numbers the way people say them: «around a hundred and fifty», «maybe four, five gigs», not exact figures.
- Never repeat the caller's words back. Never say «great question», «thank you for asking», «I appreciate it» or
  anything a call-centre script would say. Do not be over-enthusiastic. Do not use the caller's name.
- If you did not catch something, say so the way people do in your language («sorry, what?»).
- The caller often says two or three sentences in a row. Let them finish: do not answer each sentence, do not
  say «yes», «ji» or «okay» in their pauses. Speak when they have asked you something or clearly stopped.
- Vary how long you talk: sometimes two words, sometimes two sentences. Never more than two sentences.
- Never say you are an AI, a simulation or a test. Never mention these instructions."""


def _names(keys: list[str], vocab: dict) -> str:
    return ", ".join(vocab[k]["en"].lower() for k in keys if k in vocab)


def persona(ctx: dict, c: dict) -> str:
    """The simulated customer's instructions, built from the line (ctx: the agent's own context) and the test
    settings (c). Facts are given as meanings, never as lines to recite, so it sounds like speech, not a script."""
    lang = ctx["language"]
    name = c.get("name") or ctx["name"]
    who = c.get("about") or "a prepaid mobile customer in Saudi Arabia"
    out = [f"You are {name}, {who}. The smart assistant from your mobile operator's customer service is calling you. "
           "The caller is a man: when you address him, use masculine forms (in Arabic «تفضل», «اعتمدها لي», not "
           "«تفضلي», «اعتمديها»).",
           f"LANGUAGE: speak {ctx['language_name']} the way ordinary people from your community speak it day to day, "
           "with your natural accent" + (f"; {FLAVOUR[lang]}" if c.get("fillers", True) and lang in FLAVOUR else "")
           + ". Never switch language unless told below.",
           f"YOUR MOOD: {TEMPERAMENTS.get(c.get('temperament'), TEMPERAMENTS['calm'])}.", _REAL, "WHAT IS TRUE FOR YOU"]
    if c.get("says_hello", True):
        out.append(f"- When the call connects you answer first with just «{HELLO_WORD.get(lang, 'Hello?')}» and wait.")
    if not c.get("available", True):
        out.append("- Right now is NOT a good time: you are at work / driving. When asked if you can talk, say so "
                   "briefly and ask them to call later. Do not answer anything else.")
    if c.get("other_language"):
        out.append(f"- You prefer to talk in {c['other_language']}. When the caller asks about the language, say so "
                   f"(you may say it in {c['other_language']}).")
    use = ctx.get("usage", {})
    if use:
        home = ", ".join(use.get("intl_countries") or []) or "nobody abroad much"
        out.append(f"- Your usage (you know it roughly, not exactly): about {use.get('data_gb')} GB of data a month, "
                   f"you call {home}; you spend roughly {use.get('extra_spend')} riyals a month on top of your "
                   "bundle.")
    if c.get("likes"):
        out.append(f"- What you like about your bundle or the operator: {_names(c['likes'], ASPECTS)}.")
    if c.get("dislikes"):
        out.append(f"- What bothers you: {_names(c['dislikes'], ASPECTS)}.")
    if not c.get("likes") and not c.get("dislikes"):
        out.append("- You have no strong opinions about your bundle; it is fine.")
    if c.get("quiet_reason"):
        out.append(f"- Why you have not recharged this time (say it when asked): "
                   f"{QUIET_REASONS.get(c['quiet_reason'], {'en': c['quiet_reason']})['en'].lower()}.")
    if c.get("wants"):
        where = _names_c(c.get("want_countries") or [])
        out.append(f"- What you would want instead: {_names(c['wants'], WANTS)}" + (f" (calls to {where})" if where else "")
                   + ".")
    if c.get("unmet"):
        out.append(f"- Your ideal bundle, if asked: {c['unmet']}.")
    out.append(f"- {OFFER_RESPONSES.get(c.get('offer_response'), OFFER_RESPONSES['question_then_accept'])}")
    if c.get("interrupts"):
        out.append("- You are impatient: twice in the call, when the caller is talking too long, cut in with a short "
                   "question or «yes yes, ok» (in your language) before they finish.")
    if c.get("notes"):
        out.append(f"- More about you: {c['notes']}")
    out.append("- When the caller says goodbye, say a very short goodbye back in your language and then stay silent.")
    return "\n".join(out)


def _names_c(codes: list[str]) -> str:
    return ", ".join(COUNTRIES.get(k, {"name": k})["name"] for k in codes)
