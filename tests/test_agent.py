import asyncio

import pytest

from agent import script, speech
from agent.state import CallState
from agent.watchdog import Watchdog, clean, correction_for, extract_schema
from shared.domain import LANGUAGES

CTX = {"call_id": "C-1", "line_id": "L-0001", "kind": "pre_recharge", "name": "Imran", "language": "ur",
       "language_name": "Urdu", "language_code": "ur-PK", "operator": "Virgin Mobile", "bundle": "Flex 30",
       "bundle_ids": ["FLEX-30", "HOME-40"], "catalog": ["FLEX-30 = Flex 30", "HOME-40 = Home Talk 40"],
       "usage": {"data_gb": 4, "local_min": 120, "intl_min": 160, "intl_countries": ["Pakistan"], "extra_spend": 56},
       "offer": {"bundle_id": "HOME-40", "text": "Home Talk 40: 40 riyals", "why": ["saves_money"]}}


@pytest.mark.parametrize("lang", sorted(LANGUAGES))
@pytest.mark.parametrize("kind", ["pre_recharge", "missed_recharge"])
def test_every_fixed_piece_fits_the_barge_in_budget(lang, kind):
    ctx = {**CTX, "language": lang, "kind": kind}
    for piece in script.greeting_pieces(ctx) + [script.closing(ctx)]:
        assert script.fits_budget(piece, lang), piece


def test_instructions_forbid_discounts_and_name_the_offer():
    text = script.instructions(CTX)
    assert "no discounts" in text.lower() and "Home Talk 40" in text and "OTP" in text
    assert "«" + script.closing(CTX) + "»" in text


def test_placeholder_detection():
    assert speech.is_placeholder("<pause>") and speech.is_placeholder("[silence] (waits)")
    assert not speech.is_placeholder("Hello (Imran)") and not speech.is_placeholder("")


def test_closing_ends_the_call_and_a_fragment_does_not():
    st = CallState(CTX)
    assert not speech.closing_said(st, "شکریہ")  # "thank you" alone appears mid-call
    assert not st.closing
    assert speech.closing_said(st, script.closing(CTX))


def test_clean_drops_anything_outside_the_vocabulary():
    got = clean({"likes": ["coverage", "vibes"], "agent_offered": "FAKE-1", "offer_response": "maybe",
                 "quiet_reason": "aliens", "unmet": [{"want": "more_intl", "countries": ["BD", "XX"], "max_price": 0}]},
                ["HOME-40"])
    assert got["likes"] == ["coverage"] and got["agent_offered"] is None and got["offer_response"] == "not_offered"
    assert got["quiet_reason"] is None and got["unmet"][0]["countries"] == ["BD"] and got["unmet"][0]["max_price"] is None


def test_schema_lists_the_bundle_ids():
    assert "HOME-40" in extract_schema(["HOME-40"])["properties"]["agent_offered"]["enum"]


def test_guard_corrections():
    assert correction_for({"invented_offer": True}) and correction_for({"asks_sensitive": True})
    assert correction_for({"invented_offer": False, "asks_sensitive": False}) is None


def run(coro):
    return asyncio.run(coro)


def test_watchdog_records_attributes_and_passes_one_offer_update():
    async def go():
        st = CallState(CTX)
        st.add_turn("agent", "hello")
        st.add_turn("person", "پاکستان کال کرنے میں بیلنس ختم ہو جاتا ہے")
        posted, spoken = [], []

        async def llm(prompt, schema):
            return {"language_ok": True, "dislikes": ["intl_minutes"], "wants": ["more_intl"], "offer_response": "not_offered"}

        async def post(body):
            posted.append(body)
            return {"ok": True, "offer": {"bundle_id": "HOME-60", "text": "Home Talk 60", "why": ["what_they_asked"]}}

        async def speak(text):
            spoken.append(text)

        w = Watchdog(CTX, st, post, llm, speak)
        await w.extract(final=False)
        await w.extract(final=False)
        await w.finalize()
        items = [e for e in st.events if e["type"] == "watchdog.items"]
        assert len(items) == 1 and items[0]["turn"] == 1
        assert {i["kind"] for i in items[0]["items"]} == {"dislikes", "wants"}
        assert len(spoken) == 1 and "Home Talk 60" in spoken[0]  # bounded: one update a call
        assert posted[0]["summary_ar"] == "" and len(posted) == 3

    run(go())


def test_watchdog_never_breaks_the_call():
    async def go():
        st = CallState(CTX)
        st.add_turn("person", "hi")

        async def llm(prompt, schema):
            raise RuntimeError("model down")

        async def nothing(*_):
            return {}

        w = Watchdog(CTX, st, nothing, llm, nothing)
        assert await w.extract(final=True) is None
        await w.check_agent("anything")
        assert [e["type"] for e in st.events] == ["watchdog.error", "watchdog.error"]

    run(go())


def test_any_goodbye_counts_as_the_closing_but_not_mid_call_words():
    from agent.speech import says_goodbye

    assert says_goodbye("أكيد، ما في مشكلة. مع السلامة.", "ar")
    assert says_goodbye("Okay, bye bye!", "ur")
    assert says_goodbye("ٹھیک ہے، اللہ حافظ", "ur")
    assert not says_goodbye("سلام Imran! میں Virgin Mobile سے بول رہی ہوں۔", "ur")
    assert not says_goodbye("هلا Majed، معك مساعدة Virgin Mobile.", "ar")
    assert not says_goodbye("I am byegone", "en")


@pytest.mark.parametrize("lang", sorted(LANGUAGES))
@pytest.mark.parametrize("kind", ["pre_recharge", "missed_recharge"])
def test_opening_discloses_assistant_and_recording_in_every_language(lang, kind):
    ctx = {**CTX, "language": lang, "kind": kind}
    pieces = script.greeting_pieces(ctx)
    smart = {"ar": "المساعد الذكي", "ur": "اسمارٹ اسسٹنٹ", "bn": "স্মার্ট সহকারী", "hi": "स्मार्ट असिस्टेंट"}
    assert smart.get(lang, "smart assistant") in pieces[0]  # who is calling: a smart assistant, not a person
    assert "AI" not in pieces[0] and "Virgin" not in pieces[0] and "ذكاء اصطناعي" not in pieces[0]  # team rule, 8 Dec
    assert pieces[1] == script.RECORDED[lang]  # that the call is recorded, before anything else is asked
    assert pieces[2] == script.WHY[kind][lang] and pieces[-1] == script.ASK[lang]
    said = script.say_greeting(pieces)
    assert all(p in said for p in pieces) and "one natural, warm breath" in said  # still said in one go


def test_instructions_allow_honest_disclosure():
    text = script.instructions(CTX)
    assert "smart assistant" in text and "Never claim to be a person" in text
    assert "Virgin" not in text and "masculine" in text
    assert "Do not say you are recording" not in text


def test_invented_pause_terms_are_corrected_with_the_exact_terms():
    ctx = {**CTX, "actions": ["pause = Pause 30: keep your number for 30 days for 10 riyals", "care = care team"]}
    fix = correction_for({"invented_pause": True}, ctx)
    assert fix and "30 days for 10 riyals" in fix and "no free pause" in fix
    assert "Pause 30" in correction_for({"invented_pause": True})  # still corrects without a context


def test_guard_prompt_and_schema_cover_the_pause():
    from agent.watchdog import GUARD_SCHEMA, guard_prompt

    ctx = {**CTX, "actions": ["pause = Pause 30: keep your number for 30 days for 10 riyals"]}
    assert "invented_pause" in GUARD_SCHEMA["required"]
    assert "30 days for 10 riyals" in guard_prompt(ctx, "We can pause it for free")


def test_watchdog_passes_on_a_pause_from_the_server():
    async def go():
        ctx = {**CTX, "action_ids": ["pause", "care"], "actions": ["pause = Pause 30: 10 riyals for 30 days"]}
        st = CallState(ctx)
        st.add_turn("person", "میں ایک مہینے کے لیے پاکستان جا رہا ہوں")
        spoken = []

        async def llm(prompt, schema):
            assert "pause" in schema["properties"]["agent_offered"]["enum"]
            return {"language_ok": True, "quiet_reason": "travel", "agent_offered": "pause"}

        async def post(body):
            assert body["agent_offered"] == "pause" and body["quiet_reason"] == "travel"
            return {"ok": True, "action": {"type": "pause", "text": "Pause 30: 10 riyals for 30 days"}}

        async def speak(text):
            spoken.append(text)

        w = Watchdog(ctx, st, post, llm, speak)
        await w.extract(final=False)
        await w.extract(final=False)
        assert len(spoken) == 1 and "10 riyals for 30 days" in spoken[0] and "Do not suggest a bundle" in spoken[0]
        assert any(e["type"] == "watchdog.action_update" for e in st.events)

    run(go())


def test_listener_confidence_reaches_the_record():
    """A live call's labels carry the listener's confidence, so an unclear answer weighs less (engine.statements)."""
    raw = {"quiet_reason": "price", "likes": [], "dislikes": ["price"], "wants": [],
           "confidence": {"quiet_reason": 0.45, "likes": 0, "dislikes": 1.7, "wants": 0}}
    got = clean(raw, [])
    assert got["confidence"] == {"quiet_reason": 0.45, "dislikes": 1.0}
    assert "confidence" in extract_schema([])["required"]
    assert clean({"quiet_reason": "price"}, [])["confidence"] == {}


def test_arabic_calls_speak_najdi_and_keep_going_through_listening_sounds():
    ar = {**CTX, "language": "ar"}
    text = script.instructions(ar)
    assert "Najdi" in text and "المساعد الذكي" in script.greeting_pieces(ar)[0]  # «مساعد ذكي», no brand name
    assert "Najdi" not in script.instructions(CTX)  # only Arabic calls get the dialect guide
    assert "keep going" in text and "never start your sentence again" in text
    assert "CURRENT bundle" in text  # no invented features of the bundle they already have


def test_practice_mode_customer_answers_the_person_not_an_agent():
    from types import SimpleNamespace as NS
    from livekit import rtc
    from agent.customer import is_caller

    agent = NS(identity="agent-AJ_1", kind=rtc.ParticipantKind.PARTICIPANT_KIND_AGENT)
    person = NS(identity="you-agent-C-1", kind=rtc.ParticipantKind.PARTICIPANT_KIND_STANDARD)
    other = NS(identity="customer-C-1", kind=rtc.ParticipantKind.PARTICIPANT_KIND_STANDARD)
    assert is_caller(agent, False) and not is_caller(person, False)
    assert is_caller(person, True) and not is_caller(agent, True) and not is_caller(other, True)


def test_watchdog_briefs_a_better_offer_quietly_instead_of_speaking_it():
    """Spoken at once, an offer update collided with the customer's answer (7 Dec): it goes to brief()."""
    async def go():
        st = CallState(CTX)
        st.add_turn("agent", "hello")
        st.add_turn("person", "النت يخلص بسرعة")
        spoken, briefed = [], []

        async def llm(prompt, schema):
            return {"language_ok": True, "dislikes": ["data"], "wants": ["more_data"], "offer_response": "not_offered"}

        async def post(body):
            return {"ok": True, "offer": {"bundle_id": "MAX-115", "text": "Max 115", "why": ["what_they_asked"]}}

        async def speak(text):
            spoken.append(text)

        async def brief(text):
            briefed.append(text)

        await Watchdog(CTX, st, post, llm, speak, brief=brief).extract(final=False)
        assert spoken == [] and len(briefed) == 1 and "Max 115" in briefed[0]

    run(go())
