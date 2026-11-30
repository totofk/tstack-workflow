#!/usr/bin/env python3
"""PreToolUse(Agent): under TSTACK_HEADLESS, deny an Agent launched with run_in_background.

`claude -p` exits with its reply and takes background agents with it (retro 2026-11-27 §3.3 d:
8a774ebd 11-25, two background verify launches lost with the run).
"""
import json
import os
import sys

REASON = "headless: run the verifier in the foreground"


def decide(payload: dict, headless: bool):
    ti = payload.get("tool_input") or {}
    if headless and payload.get("tool_name") == "Agent" and ti.get("run_in_background") is True:
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": REASON}}
    return None


def selftest():
    # 8a774ebd 2026-11-25T06:31:21Z input shape.
    call = {"tool_name": "Agent", "tool_input": {"description": "CES-5711 r4 verify rerun A-E", "subagent_type": "verify",
                                                 "run_in_background": True, "prompt": "# CES-5711 round 4 — verify RERUN"}}
    out = decide(call, headless=True)
    assert out and out["hookSpecificOutput"]["permissionDecision"] == "deny" and out["hookSpecificOutput"]["permissionDecisionReason"] == REASON, out
    assert decide(call, headless=False) is None
    fg = {"tool_name": "Agent", "tool_input": dict(call["tool_input"], run_in_background=False)}
    assert decide(fg, headless=True) is None
    assert decide({"tool_name": "Bash", "tool_input": {"run_in_background": True}}, headless=True) is None
    print("headless-agent-gate selftest ok")


def main():
    try:
        out = decide(json.load(sys.stdin), bool(os.environ.get("TSTACK_HEADLESS")))
    except Exception:
        return
    if out:
        print(json.dumps(out))


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        main()
