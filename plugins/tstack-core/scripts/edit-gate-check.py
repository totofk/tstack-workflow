#!/usr/bin/env python3
"""PreToolUse hook on Edit/Write/NotebookEdit: block file mutation unless armed.

Scope (agreed 2026-07-09): a file is gated only when it lives inside a git
work tree AND is not gitignored — i.e. real project files. Everything else
(temp, scratchpad, Claude's memory dir, ignored/generated files, any dir
that isn't a repo) is free to write.

Armed by: a go-word this turn (.arm) or an explicit session arm (.arm-session),
both written by edit-gate-arm.py. A new user message clears .arm; .arm-session
persists until the user says lock. Claude cannot arm either flag itself.

Headless (2026-11-02 retro §3.1): a `claude -p` run launched with
TSTACK_HEADLESS=1 has nobody to type a go-word — the card the user put into
the pipeline is that session's go-word — so the gate allows and writes one
row `edit-gate  allow source: env TSTACK_HEADLESS` to ~/.claude/turn-check.log
(the retro's headless side keys on that source). Typed sessions unchanged.

Exit 0 = allow. Exit 2 = block with feedback to Claude.
"""
import sys, json, re, os, subprocess, tempfile, time

GATED_TOOLS = {"Edit", "Write", "NotebookEdit"}
HEADLESS_ENV = "TSTACK_HEADLESS"
LOG = os.path.expanduser("~/.claude/turn-check.log")
BLOCK_MSG = (
    "Edit blocked by edit-gate: no go-word from the user this turn and no "
    "session arm. Show the user the intended change (ready-to-apply diff), "
    "then wait for a go-word (apply / fix it / ทำเลย / แก้เลย / ...) or "
    "'arm session'/'ปลดล็อค session' for the whole session. If the user's message "
    "clearly intended action but used a word not in the go-word list, "
    "offer to add it to $CLAUDE_PLUGIN_DATA/edit-gate-words.txt. "
    "No second attempt this turn — show the diff and ask for a go-word."
)

# .md/.mdx living in tool scratch dirs stay free even inside a repo.
SCRATCH_DOC_DIRS = ("/.cursor/", "/.wolf/", "/openspec/")


def flag_paths(session_id: str):
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", session_id or "default")
    base = tempfile.gettempdir()
    return (
        os.path.join(base, f"claude-edit-gate-{safe}.arm"),
        os.path.join(base, f"claude-edit-gate-{safe}.arm-session"),
    )


def is_gated_path(target: str) -> bool:
    # Fast-path exemptions — skip the git subprocesses entirely.
    if target.startswith(tempfile.gettempdir()) or "/scratchpad/" in target:
        return False
    if target.endswith((".md", ".mdx")) and any(seg in target for seg in SCRATCH_DOC_DIRS):
        return False

    # New files: walk up to the nearest existing dir to ask git about it.
    d = os.path.dirname(target) or "."
    while d and d != "/" and not os.path.isdir(d):
        d = os.path.dirname(d)
    if not d or not os.path.isdir(d):
        return True  # unresolvable parent — fail toward protection

    try:
        r = subprocess.run(
            ["git", "-C", d, "rev-parse", "--is-inside-work-tree"],
            capture_output=True, timeout=5,
        )
        if r.returncode != 0 or r.stdout.strip() != b"true":
            return False  # not inside a git work tree → free
        r = subprocess.run(
            ["git", "-C", d, "check-ignore", "-q", "--", target],
            capture_output=True, timeout=5,
        )
        return r.returncode != 0  # ignored → free; tracked/trackable → gated
    except Exception:
        return True  # git hiccup on a repo-ish path: fail toward protection


def log(session_id: str, detail: str) -> None:
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')}\t{session_id}\tedit-gate\t{detail}\n")
    except OSError:
        pass


def decide(d, env=os.environ):
    """Hook payload -> None to allow, else the block message. A headless allow is logged with its source."""
    if d.get("tool_name", "") not in GATED_TOOLS:
        return None
    target = (d.get("tool_input", {}) or {}).get("file_path", "") or ""
    if not is_gated_path(target):
        return None
    sid = d.get("session_id", "") or "default"
    if env.get(HEADLESS_ENV):
        log(sid, f"allow source: env {HEADLESS_ENV} — {target}")
        return None
    arm, arm_session = flag_paths(sid)
    if os.path.exists(arm) or os.path.exists(arm_session):
        return None
    return BLOCK_MSG


def main() -> None:
    try:
        d = json.load(sys.stdin)
    except Exception:
        sys.exit(0)  # fail-open on malformed input; don't wedge the session
    msg = decide(d)
    if msg:
        print(msg, file=sys.stderr)
        sys.exit(2)


def selftest():
    global LOG
    real_log, real_size = LOG, os.path.getsize(LOG) if os.path.exists(LOG) else None
    tmp = tempfile.mkdtemp(prefix="edit-gate-check-selftest-")
    LOG = os.path.join(tmp, "turn-check.log")
    # Flags go to tmp/flags; the fake repo at tmp/repo is then outside gettempdir() and gated.
    os.makedirs(os.path.join(tmp, "flags"))
    tempfile.tempdir = os.path.join(tmp, "flags")
    repo = os.path.join(tmp, "repo")
    os.makedirs(repo)
    subprocess.run(["git", "-C", repo, "init", "-q"], check=True)
    sid = "edit-gate-check-selftest"
    edit = {"tool_name": "Edit", "session_id": sid, "tool_input": {"file_path": os.path.join(repo, "a.py")}}

    def rows():
        return open(LOG, encoding="utf-8").read().splitlines() if os.path.exists(LOG) else []

    assert decide(edit, {}) == BLOCK_MSG  # repo file, no arm, no marker -> block
    assert decide(dict(edit, tool_name="Read"), {}) is None
    assert decide(dict(edit, tool_input={"file_path": os.path.join(tmp, "flags", "x.txt")}), {}) is None  # temp dir is free
    assert rows() == []
    # Headless marker: allowed and logged with the source (no .arm written by anyone).
    assert decide(edit, {HEADLESS_ENV: "1"}) is None
    r = rows()
    assert len(r) == 1 and r[0].split("\t")[1:3] == [sid, "edit-gate"] and f"allow source: env {HEADLESS_ENV}" in r[0], r
    # Interactive arm still works and writes no row.
    arm, _ = flag_paths(sid)
    open(arm, "w").close()
    assert decide(edit, {}) is None and len(rows()) == 1
    os.remove(arm)
    assert decide(edit, {}) == BLOCK_MSG

    tempfile.tempdir = None
    assert (os.path.getsize(real_log) if os.path.exists(real_log) else None) == real_size, "real log was written"
    import shutil
    shutil.rmtree(tmp)
    print("edit-gate-check selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        main()
