"""Reading what the agent said: placeholder markers, and whether the closing was said. Plain functions."""

from __future__ import annotations

import re

from agent import script
from agent.state import CallState

#: A turn that is only bracketed markers («<pause>», «[silence]», «(waits)») is not speech: the person heard nothing.
_PLACEHOLDER = re.compile(r"^\s*(?:[<{\[(][^>}\])]*[>}\])]\s*)+$")
SENTENCE_ENDS = (".", "!", "?", "؟", "।", "…", "۔")
PLACEHOLDER_RESCUES = 3
CLOSING_ATTEMPTS = 2  # the goodbye may be started twice; then the line ends whether or not it finished


def is_placeholder(text: str) -> bool:
    return bool(_PLACEHOLDER.match(text or ""))


def rescue_placeholder(state: CallState) -> str | None:
    state.event("agent.placeholder")
    if state.placeholder_rescues >= PLACEHOLDER_RESCUES:
        return None
    state.placeholder_rescues += 1
    return ("You produced a marker, not speech, so the customer heard NOTHING and is still waiting. Only spoken "
            f"{state.ctx['language_name']} reaches them. Say what you owe them now, out loud.")


def spoken_form(text: str) -> str:
    """Text as a transcriber hears it: lower case, letters only, repeated letters collapsed."""
    letters = re.sub(r"[^\w\s]|\d|_", " ", (text or "").lower())
    return " ".join(re.sub(r"(\w)\1+", r"\1", letters).split())


def says(text: str, sentence: str) -> bool:
    target = spoken_form(sentence)
    return bool(target) and target in spoken_form(text)


def says_goodbye(text: str, lang: str) -> bool:
    """A goodbye in any wording: whole words, never inside another word."""
    heard = f" {spoken_form(text)} "
    return any(f" {spoken_form(g)} " in heard for g in script.GOODBYES.get(lang, []) + script.GOODBYES["en"])


def closing_said(state: CallState, text: str) -> bool:
    """True when the agent has said the closing and the line should drop once it finishes. The WHOLE closing
    sentence is matched, never a fragment: «Thank you» alone appears mid-call. A goodbye in other words
    («مع السلامة») counts too: it is never said mid-call, and missing it left the line open."""
    if not state.closing and (says(text, script.closing(state.ctx).rstrip("!.۔।"))
                              or says_goodbye(text, state.ctx["language"])):
        state.closing = True
        state.event("call.closing_started")
    if state.closing and text.strip():
        state.closing_attempts += 1
        finished = text.rstrip().endswith(SENTENCE_ENDS)
        if finished or state.closing_attempts >= CLOSING_ATTEMPTS:
            state.event("call.closing_said", attempts=state.closing_attempts, finished=finished)
            return True
    return False
