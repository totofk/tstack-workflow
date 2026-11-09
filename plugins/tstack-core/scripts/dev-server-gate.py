#!/usr/bin/env python3
"""PreToolUse gate: dev servers are user-run. Deny if port already listening, ask otherwise.

Headless (2026-11-06 retro §3.1 (a)): a `claude -p` run marked TSTACK_HEADLESS
has nobody to answer an ask — 9 of 12 operator sessions lost their first
`next dev` to it — so a free port is allowed; a listener is still denied. The
port is read from the command only, never from the brief (Hermes names
worktrees by branch, not port).
"""
import json
import os
import re
import subprocess
import sys

# ponytail: whole-command regex; a dev-string inside quotes can false-positive — worst case an extra ask
DEV = re.compile(r"\b(pnpm|npm|yarn|bun)\s+(run\s+)?(dev|start:dev)\b|\bnext\s+dev\b")


def port_of(cmd: str) -> str:
    m = re.search(r"(?:-p|--port)[=\s]+(\d+)|\bPORT=(\d+)", cmd)
    return next((g for g in (m.groups() if m else ()) if g), "3000")


def decide(cmd: str, listening: bool, headless: bool):
    """-> (decision, reason), or None when the command does not start a dev server."""
    if not DEV.search(cmd):
        return None
    port = port_of(cmd)
    if listening:
        return "deny", (f"Dev server already listening on port {port} (user-run). "
                        f"Use http://localhost:{port} directly — do not start another server.")
    if headless:
        return "allow", f"No listener on port {port}; headless run (TSTACK_HEADLESS), nobody can answer an ask — start allowed."
    return "ask", (f"No listener on port {port}. The user usually runs dev servers themselves — "
                   "confirm before starting one.")


def main():
    d = json.load(sys.stdin)
    cmd = d.get("tool_input", {}).get("command", "")
    if not DEV.search(cmd):
        sys.exit(0)
    lsof = subprocess.run(["lsof", "-nP", f"-iTCP:{port_of(cmd)}", "-sTCP:LISTEN"], capture_output=True, text=True)
    decision, reason = decide(cmd, bool(lsof.stdout.strip()), bool(os.environ.get("TSTACK_HEADLESS")))
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                             "permissionDecision": decision, "permissionDecisionReason": reason}}))


def selftest():
    assert decide("ls -la", False, True) is None
    assert decide("pnpm dev", False, False)[0] == "ask"
    assert decide("pnpm dev", False, True)[0] == "allow"  # 608a66f4:9 and the 8 other refusals
    for cmd in ("pnpm dev -p 3001", "PORT=3001 next dev", "bun run start:dev --port=3001"):
        out = decide(cmd, True, True)
        assert out[0] == "deny" and "3001" in out[1], (cmd, out)
    assert decide("npm run dev", True, False)[0] == "deny"
    print("dev-server-gate selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        main()
