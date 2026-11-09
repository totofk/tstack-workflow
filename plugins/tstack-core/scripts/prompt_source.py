#!/usr/bin/env python3
"""Shared classifier for UserPromptSubmit hooks: who wrote this prompt?

A hook sees every prompt-shaped message, not only what the user typed:
task-notifications of finished background work, sibling-agent hand-backs,
slash-command expansions, scheduled-task preambles, bash-input echoes.
Two hooks need the same answer (edit-gate-arm: "may this message touch the
arm?", terse-by-lang: "may this message set the chat language?"), so the
patterns live here once.

kind(prompt) -> "empty" | "queued" | "injected" | "pasted" | "typed"
  queued   : an event the harness queued into the session — forensics
             2026-10-08 class D1/hole 2 (task-notification, hand-back,
             cross-session message). Must never arm, lock, or set language.
  injected : harness/command text the user did not write as prose
             (slash command, scheduled preamble, bash-input echo, viewer
             context). Must never set language; arming is the caller's call
             (/opsx:apply arms on purpose via the word "apply").
  pasted   : a long Latin-only block that reads like a resume prompt or
             report, or any start_session brief / <pasted_content> block
             whatever its length or script. Its language is not the chat
             language (19078ecf 20:57, 62a527c1 10:04, 65dfad12 13:26).
  typed    : the user's own words.
"""
import re

THAI = re.compile(r"[฀-๿]")

QUEUED_PREFIXES = (
    "<task-notification",
    "<agent-message",
    "[Subagent hand-back]",
    "Another Claude session sent a message",
    "<cross-session-message",
)
INJECTED_PREFIXES = (
    "<command-message",
    "<command-name",
    "<local-command-stdout",
    "<scheduled-task",
    "<bash-input",
    "<artifact-view-context",
    "<system-reminder",
    "<ci-monitor-event",
    "/",
)
PASTED_MARKERS = ("HANDOFF", "Resume", "resume prompt", "## ", "~/.claude/", "/Users/", "```", "Phase")
PASTED_PREFIXES = ("Background (from the session that started this one)", "<pasted_content")
SYSTEM_REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)


def has_thai(text: str) -> bool:
    return THAI.search(text or "") is not None


def is_queued(prompt: str) -> bool:
    return (prompt or "").lstrip().startswith(QUEUED_PREFIXES)


def is_brief_or_paste(prompt: str) -> bool:
    return SYSTEM_REMINDER.sub("", prompt or "").lstrip().startswith(PASTED_PREFIXES)


def is_pasted(prompt: str) -> bool:
    if is_brief_or_paste(prompt):
        return True
    p = (prompt or "").strip()
    if has_thai(p) or len(p) < 400:
        return False
    return any(m in p for m in PASTED_MARKERS) or p.count("\n") >= 8


def kind(prompt: str) -> str:
    p = (prompt or "").lstrip()
    if not p:
        return "empty"
    if p.startswith(QUEUED_PREFIXES):
        return "queued"
    if is_brief_or_paste(p):
        return "pasted"
    if p.startswith(INJECTED_PREFIXES):
        return "injected"
    if is_pasted(p):
        return "pasted"
    return "typed"


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "").lower()


def _reversed_entries(transcript_path: str):
    import json
    try:
        lines = open(transcript_path, encoding="utf-8").read().splitlines()
    except OSError:
        return
    for line in reversed(lines):
        try:
            yield json.loads(line)
        except ValueError:
            continue


def _human_text(d):
    """Text of a typed/pasted main-thread user entry; None for meta, sidechain, tool_result-only, queued or injected ones."""
    if d.get("type") != "user" or d.get("isMeta") or d.get("isSidechain"):
        return None
    c = (d.get("message") or {}).get("content")
    if isinstance(c, list):
        texts = [b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text"]
        if not texts:
            return None  # tool_result-only entry
        c = "\n".join(texts)
    return c if isinstance(c, str) and kind(c) in ("typed", "pasted") else None


def _labels(d):
    """Normalised reply-button labels of the wrap_up calls in an assistant entry; None when it has none."""
    out = None
    if d.get("type") == "assistant":
        for b in (d.get("message") or {}).get("content") or []:
            if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name", "").endswith("wrap_up"):
                out = (out or set()) | {_norm(a.get("label")) for a in (b.get("input") or {}).get("actions") or [] if isinstance(a, dict) and a.get("label")}
    return out


def is_button(prompt: str, transcript_path: str) -> bool:
    """True when the prompt equals (case/space-insensitive) a reply-button label of the last wrap_up call.

    A click arrives as a plain human turn (2db114e5 02:46 "2387 + 5040 + 3 approved" set the language to English for
    the rest of the session) — in the transcript at Stop time, not yet at UserPromptSubmit time, so the prompt's own
    entry is skipped when present. Queued / injected entries between the call and the click do not count (2026-11-06 §4.5).
    """
    want = _norm(prompt)
    for d in _reversed_entries(transcript_path):
        t = _human_text(d)
        if t is not None:
            if _norm(t) == want:
                continue
            return False
        labels = _labels(d)
        if labels is not None:
            return want in labels
    return False


def last_typed_prompt(transcript_path: str, accept=lambda c: True) -> str:
    """The most recent user message the human actually typed, from the JSONL transcript.

    Skips isMeta entries (skill expansions), tool_result entries, sidechains,
    anything kind() does not call typed/pasted, anything accept() rejects, and
    a reply-button click (its text equals a label of the wrap_up call before it).
    Returns "" when none.
    """
    held = None
    for d in _reversed_entries(transcript_path):
        t = _human_text(d)
        if t is not None:
            if held is not None:
                return held  # another human turn before it, no wrap_up between: held was typed
            if accept(t):
                held = t
            continue
        labels = _labels(d)
        if labels is not None and held is not None:
            if _norm(held) in labels:
                held = None  # a click, not typed — keep looking
            else:
                return held
    return held or ""


if __name__ == "__main__":
    import sys
    if "--selftest" in sys.argv:
        assert kind("") == "empty"
        assert kind("<task-notification>\n<task-id>a1</task-id>") == "queued"
        assert kind("[Subagent hand-back] The text below ... arm session") == "queued"
        assert kind("  <agent-message from=\"a354\">") == "queued"
        assert kind("Another Claude session sent a message while you were working") == "queued"
        assert kind("<command-message>wayfinder</command-message> <command-name>/opsx:apply</command-name>") == "injected"
        assert kind("/opsx:apply") == "injected"
        assert kind("<scheduled-task name=\"x\"> This is an automated run") == "injected"
        assert kind("<bash-input>psql -c 'select 1'</bash-input>") == "injected"
        resume = "# Resume: exit-survey apply\n\n" + ("Read ~/.claude/handoffs/exit-survey/HANDOFF.md first.\n" * 8) + "Then /opsx:apply group 2."
        assert kind(resume) == "pasted", kind(resume)
        assert kind("Background (from the session that started this one): fix the gate.") == "pasted"
        assert kind("<system-reminder>ctx</system-reminder>\nBackground (from the session that started this one): x") == "pasted"
        assert kind('<pasted_content id="a1">\nอ่าน HANDOFF ก่อน\n</pasted_content id="a1">') == "pasted"
        assert kind("<system-reminder>ctx</system-reminder>\napply") == "injected"
        assert kind("apply") == "typed"
        assert kind("ทำเลย ข้าม propose") == "typed"
        assert kind("this fix seem was fixed only single places, but what I want is component fixing") == "typed"
        assert has_thai("ขอภาษาไทยหน่อย") and not has_thai("apply")
        # Reply-button clicks (2db114e5 02:46): the click text equals a label of the last wrap_up -> not typed.
        import json
        import os
        import tempfile

        def row(**k):
            return json.dumps(k, ensure_ascii=False) + "\n"

        thai = "ขอ review PR ที่ค้างทั้งหมด"
        wrap = row(type="assistant", message={"content": [{"type": "tool_use", "name": "mcp__ccd_turn__wrap_up",
                                                           "input": {"recap": "x", "actions": [{"label": "2387 + 5040 + 3 approved"}, {"label": "Approved-no-review 5"}]}}]})
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as t:
            t.write(row(type="user", message={"role": "user", "content": thai}) + wrap
                    + row(type="user", message={"content": [{"type": "tool_result", "content": "ok"}]})
                    + row(type="user", message={"role": "user", "content": "<task-notification>x</task-notification>"}))
            path = t.name
        # Not yet in the transcript (UserPromptSubmit) ...
        assert is_button("2387 + 5040 + 3 approved", path) and is_button("2387+5040+3  APPROVED", path)
        assert not is_button("please review the other two as well", path)
        # ... and already in it (Stop): still a button, and the last typed message is the Thai one.
        with open(path, "a", encoding="utf-8") as f:
            f.write(row(type="user", message={"role": "user", "content": "2387 + 5040 + 3 approved"}))
        assert is_button("2387 + 5040 + 3 approved", path)
        assert last_typed_prompt(path) == thai
        # A typed turn after the click is typed; the click stays skipped behind it.
        with open(path, "a", encoding="utf-8") as f:
            f.write(row(type="user", message={"role": "user", "content": "please review the other two as well"}))
        assert not is_button("please review the other two as well", path)
        assert last_typed_prompt(path) == "please review the other two as well"
        assert last_typed_prompt(path, has_thai) == thai
        os.unlink(path)
        print("prompt_source selftest ok")
