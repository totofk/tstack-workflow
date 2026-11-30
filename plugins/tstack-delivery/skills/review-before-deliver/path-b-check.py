#!/usr/bin/env python3
"""Stop hook of review-before-deliver: deny a report that says "Rule source: Path B" while a reviewer file exists.

Retro 2026-11-27 §3.1 (a): da7c3caf 11-26 reported Path B in chat-commerce-api, which tracks
`.claude/agents/chat-commerce-api-code-reviewer/AGENT.md`; the bold rule in SKILL.md step 2 did not stop it.
Globs = the five locations of SKILL.md step 2.
"""
import glob
import json
import os
import subprocess
import sys

GLOBS = (".claude/skills/*reviewer*/SKILL.md", ".claude/agents/*reviewer*/AGENT.md", ".claude/agents/*reviewer*.md",
         ".agents/skills/*reviewer*/SKILL.md", ".agents/agents/*reviewer*.md")


def repo_root(cwd: str) -> str:
    r = subprocess.run(["/usr/bin/git", "-C", cwd, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else cwd


def reviewer_files(root: str):
    return sorted(os.path.relpath(f, root) for g in GLOBS for f in glob.glob(os.path.join(root, g)))


def last_reply(transcript_path: str) -> str:
    """Assistant text after the last user entry that has text."""
    texts = []
    for line in open(transcript_path, encoding="utf-8"):
        try:
            d = json.loads(line)
        except ValueError:
            continue
        c = (d.get("message") or {}).get("content")
        if d.get("type") == "user" and (isinstance(c, str) or any(isinstance(b, dict) and b.get("type") == "text" for b in c or [])):
            texts = []
        elif d.get("type") == "assistant":
            texts += [b.get("text", "") for b in c or [] if isinstance(b, dict) and b.get("type") == "text"]
    return "\n".join(texts)


def decide(reply: str, cwd: str):
    if "Rule source: Path B" not in reply:
        return None
    found = reviewer_files(repo_root(cwd))
    if not found:
        return None
    return {"decision": "block", "reason": f"review-before-deliver: the report says \"Rule source: Path B\" but {found[0]} exists in this repo — "
                                           "redo step 2 with that file as the rule source (Path A) and correct the report"}


def selftest():
    import tempfile
    import shutil
    tmp = tempfile.mkdtemp(prefix="path-b-check-")
    reviewer = os.path.join(tmp, ".claude/agents/chat-commerce-api-code-reviewer/AGENT.md")
    os.makedirs(os.path.dirname(reviewer))
    open(reviewer, "w").close()
    out = decide("## Review\nRule source: Path B (AGENTS.md)", tmp)
    assert out and ".claude/agents/chat-commerce-api-code-reviewer/AGENT.md" in out["reason"], out
    assert decide("Rule source: Path A — .claude/agents/chat-commerce-api-code-reviewer/AGENT.md", tmp) is None
    os.remove(reviewer)
    assert decide("Rule source: Path B (AGENTS.md)", tmp) is None
    shutil.rmtree(tmp)
    print("path-b-check selftest ok")


def main():
    try:
        d = json.load(sys.stdin)
        if d.get("stop_hook_active"):
            return
        out = decide(d.get("last_assistant_message") or last_reply(d.get("transcript_path") or ""), d.get("cwd") or os.getcwd())
    except Exception:
        return
    if out:
        print(json.dumps(out))


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        main()
