#!/usr/bin/env python3
"""PostToolUse hook on wrap_up: name the status token the closing message must open with.

2026-12-04 retro, decision D: the Stop check (turn-check.py wrapup-status) blocked ~33 closings a week
that opened with a header instead of the status. This one line arrives before the closing is written;
the Stop check stays as the backstop. Tokens and chat-language rule are turn-check's own.
"""
import importlib.util
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

_spec = importlib.util.spec_from_file_location("turn_check", os.path.join(HERE, "turn-check.py"))
tc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tc)


def reminder(transcript_path: str) -> str:
    # Same language decision as the Stop check (load_turn trigger + thai_expected), so the two never disagree.
    thai = tc.thai_expected(tc.load_turn(transcript_path, retry=False)[0], transcript_path)
    tokens = " / ".join(f"`{s}`" for s in tc.STATUS[thai])
    return f"Closing message: its first line starts with the task status, one of {tokens}; then the answer."


def _selftest():
    d = tempfile.mkdtemp(prefix="wrapup-reminder-")

    def t(name, prompts):
        p = os.path.join(d, name + ".jsonl")
        with open(p, "w", encoding="utf-8") as f:
            for x in prompts:
                e = x if isinstance(x, dict) else {"type": "user", "message": {"role": "user", "content": x}}
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
        return p

    # A button click is not typed text: the language comes from the typed message before it, as in the Stop check.
    box = {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": tc.WRAP_UP, "input": {"recap": "r", "actions": [{"label": "push ทั้งคู่"}]}}]}}
    assert "`รอคุณ`" in reminder(t("button-th", ["เริ่มข้อ 2", box, "push ทั้งคู่"]))
    assert "`Waiting on you`" in reminder(t("button-en", ["please start item two of the list now", box, "push ทั้งคู่"]))

    assert "`รอคุณ`" in reminder(t("th", ["เริ่มข้อ 2"])), reminder(t("th", ["เริ่มข้อ 2"]))
    assert "`Waiting on you`" in reminder(t("en", ["please start item two of the list now"]))
    assert "`รอคุณ`" in reminder(t("th-then-short", ["เริ่มข้อ 2", "ok"]))  # "ok" does not set the language
    print("wrapup-status-reminder selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        _selftest()
        sys.exit(0)
    try:
        ctx = reminder(json.load(sys.stdin).get("transcript_path") or "")
    except Exception:
        sys.exit(0)
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": ctx}}, ensure_ascii=False))
