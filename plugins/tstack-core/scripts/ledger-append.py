#!/usr/bin/env python3
"""Append one validated row to the dispatch ledger, stub rows from a transcript, or set an outcome.

    ledger-append --session 1a2b3c4d --agent a7da4073 --lane verify --weight heavy \
        --turns 42 --cost 139.4k --wall 12.5 --outcome correct --note "s1-s7 pass" [--model ID]
    ledger-append --stub <transcript.jsonl> --session 1a2b3c4d
    ledger-append --outcome a7da4073 correct [--note "s1-s7 pass"]

Ledger: $CLAUDE_PLUGIN_DATA/dispatch-ledger.tsv, else this plugin's data dir
(Bash calls from a session do not get CLAUDE_PLUGIN_DATA). The date is today.
The model id comes from ~/.claude/agents/<lane>.md (`model: opus` ->
claude-opus-5-5) unless --model is given. `-` marks an unknown value and is
meant for backfill only.

Rejected (2026-10-25 retro: drift the weekly retro had to clean by hand):
turns that are not an integer ("59 tool uses", blank), cost not in
`<N.N>k tok` or `$x` form ("139419tok"), an outcome outside
correct | partial | blocked | wrong | pending | -, tabs or newlines in any field,
a lane that is neither a file in ~/.claude/agents/ nor one of ALIASES
(review, retro — these need --model; 2026-11-06 retro §3.3 a: forensics /
diagnose / prototype / apply were ad-hoc spellings of research / implement).
Exit 2 with the reason on a rejected row; nothing is written.

--stub (2026-11-02 retro §3.2: 36 of ≈48 hand-backs never written): the
turn-check Stop hook passes the main transcript; every agent it dispatched
is already there — a foreground Agent result is a `toolUseResult` with
agentId / agentType / resolvedModel / totalTokens / totalToolUseCount /
totalDurationMs (3b95c05c); a background launch carries agentId, isAsync and
description, and its <task-notification> brings <status> and <usage>
(00b15f8b). The notification is a `user` row only when it lands while the
main session is idle; mid-turn it is a queue-operation row (`content`) and a
queued_command attachment (`attachment.prompt`) with no `user` row, so all
three are read (2026-11-20 retro item 5: 1 of 13 sampled background agents
had a `user` row, 544a0e15 got 0 of 3 rows). Joined on agentId, one row per agent not
yet in the ledger: model = resolvedModel, lane = subagent_type (else
other:<agentType>), weight -, turns = tool uses, cost = tokens as <N.N>k,
wall = minutes, outcome `pending` (`blocked` with - turns/cost when the
agent was stopped with its parent). A scheduled session's rows carry the
note "scheduled, unjudged" and stay pending. --outcome <agent> <value>
rewrites that row in place: main's judgment after checking the result.
"""
import argparse
import json
import os
import re
import sys
import tempfile
import time

HEADER = "date\tsession\tagent\tmodel\tlane\tweight\tturns\tcost_usd\twall_min\toutcome\tnote"
OUTCOMES = ("correct", "partial", "blocked", "wrong", "pending", "-")
JUDGED = ("correct", "partial", "blocked", "wrong")
MODEL_IDS = {"opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5", "haiku": "claude-haiku-5-5", "fable": "claude-fable-5-1"}
AGENTS_DIR = os.path.expanduser("~/.claude/agents")
# Lanes with no agents file that the retro stats already group (2026-11-06 retro §3.3 a: 50 + 25 rows); need --model.
ALIASES = ("review", "retro")


def ledger_path() -> str:
    data = os.environ.get("CLAUDE_PLUGIN_DATA") or os.path.expanduser("~/.claude/plugins/data/tstack-core-tstack-workflow")
    return os.path.join(data, "dispatch-ledger.tsv")


def model_for(lane: str, model: str, agents_dir: str = AGENTS_DIR) -> str:
    """--model, else the lane file's id. A lane that is neither a file, an alias nor the stub's other:<type> is rejected."""
    path = os.path.join(agents_dir, lane + ".md")
    if os.path.exists(path):
        if model:
            return model
        m = re.search(r"^model:\s*(\S+)", open(path, encoding="utf-8").read(), re.M)
        if not m:
            raise ValueError(f"{lane}.md has no model: line — pass --model")
        return MODEL_IDS.get(m.group(1), m.group(1))
    if lane in ALIASES or lane.startswith("other:"):
        if model:
            return model
        raise ValueError(f"lane {lane!r} has no lane file — pass --model with the exact id")
    raise ValueError(f"lane {lane!r}: not a file in {agents_dir} and not an alias ({' | '.join(ALIASES)})")


def cost(v: str) -> str:
    v = v.strip()
    m = re.fullmatch(r"(\d+(?:\.\d+)?)k(?: tok)?", v)
    if m:
        return f"{float(m.group(1)):.1f}k tok"
    if re.fullmatch(r"\$\d+(?:\.\d+)?", v) or v == "-":
        return v
    raise ValueError(f"cost {v!r}: use <N.N>k tok (e.g. 139.4k) or $x (e.g. $0.25)")


def row(a, agents_dir: str = AGENTS_DIR) -> str:
    turns = a.turns.strip()
    if not (turns.isdigit() or turns == "-"):
        raise ValueError(f"turns {a.turns!r}: an integer, or - when unknown")
    wall = a.wall.strip()
    if not (re.fullmatch(r"\d+(?:\.\d+)?", wall) or wall == "-"):
        raise ValueError(f"wall_min {a.wall!r}: a number of minutes, or -")
    if a.outcome not in OUTCOMES:
        raise ValueError(f"outcome {a.outcome!r}: one of {' | '.join(OUTCOMES)}")
    fields = [a.date or time.strftime("%Y-%m-%d"), a.session, a.agent, model_for(a.lane, a.model, agents_dir),
              a.lane, a.weight, turns, cost(a.cost), wall, a.outcome, a.note]
    for name, f in zip(HEADER.split("\t"), fields):
        if not f.strip() or re.search(r"[\t\r\n]", f):
            raise ValueError(f"{name} {f!r}: empty, or holds a tab/newline")
    return "\t".join(f.strip() for f in fields)


def read_rows(path: str):
    try:
        lines = open(path, encoding="utf-8").read().splitlines()
    except OSError:
        return []
    if lines and lines[0] != HEADER:
        raise ValueError(f"{path}: header differs from {HEADER!r}")
    return lines


def append(line: str, path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fresh = not read_rows(path)
    with open(path, "a", encoding="utf-8") as f:
        f.write((HEADER + "\n" if fresh else "") + line + "\n")


def set_outcome(path: str, agent: str, outcome: str, note: str = None) -> str:
    """Rewrite the agent's row in place with the judged outcome (and note); the new row."""
    if outcome not in JUDGED:
        raise ValueError(f"outcome {outcome!r}: one of {' | '.join(JUDGED)}")
    if note is not None and (not note.strip() or re.search(r"[\t\r\n]", note)):
        raise ValueError(f"note {note!r}: empty, or holds a tab/newline")
    lines = read_rows(path)
    for i, ln in enumerate(lines):
        f = ln.split("\t")
        if i and len(f) == 11 and f[2] == agent:
            f[9] = outcome
            if note is not None:
                f[10] = note.strip()
            lines[i] = "\t".join(f)
            with open(path, "w", encoding="utf-8") as out:
                out.write("\n".join(lines) + "\n")
            return lines[i]
    raise ValueError(f"agent {agent!r} has no row in {path}")


def text_of(d) -> str:
    """Text of a `user` transcript row (string or text blocks); "" otherwise."""
    if d.get("type") != "user":
        return ""
    c = (d.get("message") or {}).get("content")
    if isinstance(c, list):
        c = "\n".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    return c if isinstance(c, str) else ""


def notice_of(d) -> str:
    """Text that may hold a <task-notification>: a `user` row, a queue-operation row or a queued_command attachment."""
    if d.get("type") == "queue-operation":
        s = d.get("content")
    elif d.get("type") == "attachment":
        s = (d.get("attachment") or {}).get("prompt")
    else:
        s = text_of(d)
    return s if isinstance(s, str) else ""


def tag(s: str, name: str) -> str:
    m = re.search(rf"<{name}>(.*?)</{name}>", s, re.S)
    return m.group(1).strip() if m else ""


def agents_in(transcript_path: str, agents_dir: str = AGENTS_DIR):
    """agentId -> dict(model, lane, turns, cost, wall, outcome, note) for every dispatch the transcript holds.

    lane = subagent_type when it is a lane file, else other:<subagent_type or agentType> (general-purpose, Explore …).
    """
    uses, launches, out, scheduled = {}, {}, {}, None
    for line in open(transcript_path, encoding="utf-8"):
        try:
            d = json.loads(line)
        except ValueError:
            continue
        s = text_of(d)
        if s.strip() and scheduled is None and not d.get("isMeta"):
            scheduled = s.lstrip().startswith("<scheduled-task") or bool(os.environ.get("CLAUDE_SESSION_SCHEDULED"))
        if d.get("type") == "assistant":
            for b in (d.get("message") or {}).get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == "Agent":
                    uses[b.get("id")] = b.get("input") or {}
        r = d.get("toolUseResult")
        if isinstance(r, dict) and r.get("agentId"):
            c = (d.get("message") or {}).get("content")
            tid = next((b.get("tool_use_id") for b in (c if isinstance(c, list) else []) if isinstance(b, dict) and b.get("type") == "tool_result"), None)
            inp = uses.get(tid, {})
            kind = inp.get("subagent_type") or r.get("agentType") or "agent"
            meta = {"model": r.get("resolvedModel") or "-",
                    "lane": kind if os.path.exists(os.path.join(agents_dir, kind + ".md")) else f"other:{kind}",
                    "note": r.get("description") or inp.get("description") or "-"}
            if r.get("isAsync"):
                launches[r["agentId"]] = meta
            else:
                out[r["agentId"]] = dict(meta, turns=str(r.get("totalToolUseCount", "-")), cost=f"{int(r.get('totalTokens', 0)) / 1000:.1f}k",
                                         wall=f"{int(r.get('totalDurationMs', 0)) / 60000:.1f}", outcome="pending")
        elif "<task-notification>" in notice_of(d) and tag(notice_of(d), "task-id") in launches:
            s = notice_of(d)
            meta = launches[tag(s, "task-id")]
            tokens, tools, ms = tag(s, "subagent_tokens"), tag(s, "tool_uses"), tag(s, "duration_ms")
            if tag(s, "status") == "completed" and tokens and tools and ms:
                out.setdefault(tag(s, "task-id"), dict(meta, turns=tools, cost=f"{int(tokens) / 1000:.1f}k", wall=f"{int(ms) / 60000:.1f}", outcome="pending"))
            else:
                out.setdefault(tag(s, "task-id"), dict(meta, turns="-", cost="-", wall="-", outcome="blocked", note="stopped: parent ended; " + meta["note"]))
    if scheduled:
        for v in out.values():
            v["note"] = "scheduled, unjudged; " + v["note"]
    return out


def stub(transcript_path: str, session: str, path: str, agents_dir: str = AGENTS_DIR):
    """Append a row per agent not yet in the ledger; (rows added, rows of this session still pending)."""
    lines = read_rows(path)
    known = {ln.split("\t")[2] for ln in lines[1:] if ln.count("\t") == 10}
    added = 0
    for agent, v in agents_in(transcript_path, agents_dir).items():
        if agent in known:
            continue
        a = argparse.Namespace(date=None, session=session, agent=agent, model=v["model"], lane=v["lane"], weight="-",
                               turns=v["turns"], cost=v["cost"], wall=v["wall"], outcome=v["outcome"], note=v["note"])
        append(row(a, agents_dir), path)
        added += 1
    pending = sum(1 for ln in read_rows(path)[1:] if ln.split("\t")[1:2] == [session] and ln.split("\t")[9:10] == ["pending"])
    return added, pending


def find_transcript(agent: str, root: str = os.path.expanduser("~/.claude/projects"), days: int = 3):
    """Newest main transcript (modified in the last `days`) that holds the agent's hand-back; None if none."""
    import glob
    cut = time.time() - days * 86400
    files = sorted((f for f in glob.glob(os.path.join(root, "*", "*.jsonl")) if os.path.getmtime(f) >= cut), key=os.path.getmtime, reverse=True)
    return next((f for f in files if agent in open(f, encoding="utf-8", errors="replace").read()), None)


def judge(path: str, agent: str, outcome: str, note: str = None, transcript: str = None, agents_dir: str = AGENTS_DIR) -> str:
    """set_outcome; when the row is missing (judged in the same turn the agent handed back, before turn-check's
    Stop stub — retro 2026-11-27 item 10) stub the transcript that holds the hand-back first, then judge."""
    try:
        return set_outcome(path, agent, outcome, note)
    except ValueError as e:
        if "has no row" not in str(e):
            raise
    t = transcript or find_transcript(agent)
    if not t or agent not in agents_in(t, agents_dir):
        raise ValueError(f"agent {agent!r} has no row in {path} and no recent transcript holds its hand-back (pass --transcript)")
    stub(t, os.path.basename(t)[:-len(".jsonl")], path, agents_dir)
    return set_outcome(path, agent, outcome, note)


def parser():
    p = argparse.ArgumentParser(description="Append one validated row to the dispatch ledger, stub rows from a transcript, or set an outcome.")
    for name in ("session", "agent", "lane", "weight", "turns", "cost", "wall"):
        p.add_argument("--" + name)
    p.add_argument("--outcome", nargs="+", metavar=("OUTCOME|AGENT", "OUTCOME"), help="row outcome, or `<agent id> <outcome>` to judge an existing row")
    p.add_argument("--stub", metavar="TRANSCRIPT", help="append pending rows for the agents this transcript dispatched (needs --session)")
    p.add_argument("--transcript", help="with --outcome: the transcript to stub a missing row from (default: newest one holding the agent)")
    p.add_argument("--note")
    p.add_argument("--model")
    p.add_argument("--date")
    p.add_argument("--ledger")
    return p


def selftest():
    tmp = tempfile.mkdtemp(prefix="ledger-append-selftest-")
    ledger = os.path.join(tmp, "dispatch-ledger.tsv")
    agents = os.path.join(tmp, "agents")
    os.makedirs(agents)
    with open(os.path.join(agents, "research.md"), "w") as f:
        f.write("---\nname: research\nmodel: sonnet\nmaxTurns: 80\n---\n")
    with open(os.path.join(agents, "verify.md"), "w") as f:
        f.write("---\nname: verify\nmodel: opus\nmaxTurns: 120\n---\n")
    base = ["--session", "1a2b3c4d", "--agent", "a7da4073", "--lane", "research", "--weight", "light",
            "--turns", "10", "--cost", "92.7k", "--wall", "0.7", "--outcome", "correct", "--note", "locate CarService deps"]

    def parse(*over):
        args = list(base)
        for k, v in zip(over[::2], over[1::2]):
            args[args.index(k) + 1] = v
        a = parser().parse_args(args)
        a.outcome = a.outcome[0]
        return a

    r = row(parse(), agents).split("\t")
    assert r[3] == "claude-sonnet-5-5" and r[7] == "92.7k tok" and r[6] == "10", r
    assert row(parse("--cost", "139.4k tok"), agents).split("\t")[7] == "139.4k tok"
    assert row(parse("--cost", "$0.25"), agents).split("\t")[7] == "$0.25"
    over = parse()
    over.model = "claude-opus-5-5"
    assert row(over, agents).split("\t")[3] == "claude-opus-5-5"
    # Lane = a file, an alias with --model, or the stub's other:<type>; anything else is rejected even with --model.
    for lane in ("review", "retro", "other:general-purpose"):
        alias = parse("--lane", lane)
        try:
            row(alias, agents)
            raise AssertionError(f"{lane} accepted without --model")
        except ValueError:
            pass
        alias.model = "claude-opus-5-5"
        assert row(alias, agents).split("\t")[3:5] == ["claude-opus-5-5", lane]
    adhoc = parse("--lane", "forensics")
    adhoc.model = "claude-opus-5-5"
    try:
        row(adhoc, agents)
        raise AssertionError("forensics accepted")
    except ValueError as e:
        assert "not a file" in str(e) and "review" in str(e), e
    backfill = row(parse("--turns", "-", "--cost", "-", "--wall", "-", "--outcome", "-"), agents).split("\t")
    assert backfill[6:10] == ["-", "-", "-", "-"], backfill
    for bad in (("--turns", "59 tool uses"), ("--turns", ""), ("--turns", " "), ("--cost", "139419tok"),
                ("--cost", "139419"), ("--outcome", "ok"), ("--wall", "3 min"), ("--note", "a\tb"), ("--lane", "nope")):
        try:
            row(parse(*bad), agents)
            raise AssertionError(f"accepted {bad}")
        except ValueError:
            pass
    append(row(parse(), agents), ledger)
    append(row(parse("--agent", "a4ae4a7c"), agents), ledger)
    lines = open(ledger, encoding="utf-8").read().splitlines()
    assert lines[0] == HEADER and len(lines) == 3 and all(len(ln.split("\t")) == 11 for ln in lines), lines
    with open(ledger, "w") as f:
        f.write("date\tsession\n")
    try:
        append(row(parse(), agents), ledger)
        raise AssertionError("appended under a foreign header")
    except ValueError:
        pass
    os.remove(ledger)

    # --stub: transcript shapes from 3b95c05c (foreground result, background launch + stopped notice) and 00b15f8b (completed notice).
    def entry(**k):
        return json.dumps(k, ensure_ascii=False) + "\n"

    def transcript(name, rows):
        path = os.path.join(tmp, name + ".jsonl")
        with open(path, "w", encoding="utf-8") as f:
            f.write("".join(rows))
        return path

    def use(tid, **inp):
        return entry(type="assistant", message={"content": [{"type": "tool_use", "id": tid, "name": "Agent", "input": dict(prompt="x", **inp)}]})

    def result(tid, **r):
        return entry(type="user", message={"content": [{"type": "tool_result", "tool_use_id": tid, "content": "ok"}]}, toolUseResult=r)

    def notice(agent, status, usage="", idle=False):
        """Mid-turn shape: enqueue, queued_command attachment, remove (544a0e15, b6475ee7, 3b9d5abc, e2607b54); idle adds a `user` row (b6475ee7 l.248)."""
        s = f"<task-notification>\n<task-id>{agent}</task-id>\n<status>{status}</status>\n<summary>Agent finished</summary>\n{usage}</task-notification>"
        rows = [entry(type="queue-operation", operation="enqueue", content=s), entry(type="attachment", attachment={"type": "queued_command", "prompt": s}),
                entry(type="queue-operation", operation="remove", content=s)]
        return rows + [entry(type="user", message={"role": "user", "content": s})] * idle

    typed = entry(type="user", message={"role": "user", "content": "verify ที่นี่"})
    fg = [typed, use("t1", subagent_type="verify", description="verify/opus pickup-type round 2"),
          result("t1", agentId="aa8a02b4475f1121f", agentType="verify", resolvedModel="claude-opus-5-5", status="completed",
                 totalTokens=119206, totalToolUseCount=40, totalDurationMs=927194)]
    bg_ok = [use("t2", subagent_type="research", model="opus", description="review/opus backoffice-api#2377", run_in_background=True),
             result("t2", agentId="a7d0bfc5a24da8809", isAsync=True, status="async_launched", resolvedModel="claude-opus-5-5", description="review/opus backoffice-api#2377")]
    bg_ok += notice("a7d0bfc5a24da8809", "completed", "<usage><subagent_tokens>53536</subagent_tokens><tool_uses>19</tool_uses><duration_ms>577855</duration_ms></usage>\n", idle=True)
    bg_dead = [use("t3", subagent_type="verify", description="verify/opus r3", run_in_background=True),
               result("t3", agentId="a4325dc144d1d4c34", isAsync=True, status="async_launched", resolvedModel="claude-opus-5-5", description="verify/opus r3")]
    bg_dead += notice("a4325dc144d1d4c34", "stopped")
    other = [use("t4", subagent_type="general-purpose", description="misc"), result("t4", agentId="a000000000000000d", agentType="general-purpose", resolvedModel="claude-sonnet-5-5",
                                                                                         status="completed", totalTokens=900, totalToolUseCount=3, totalDurationMs=65000)]
    bash_notice = notice("blr8q3w91", "completed")  # a background Bash command, not an agent -> no row
    p = transcript("main", fg + bg_ok + bg_dead + other + bash_notice)
    assert stub(p, "3b95c05c", ledger, agents) == (4, 3)
    rows = {ln.split("\t")[2]: ln.split("\t") for ln in read_rows(ledger)[1:]}
    assert rows["aa8a02b4475f1121f"][3:11] == ["claude-opus-5-5", "verify", "-", "40", "119.2k tok", "15.5", "pending", "verify/opus pickup-type round 2"], rows["aa8a02b4475f1121f"]
    assert rows["a7d0bfc5a24da8809"][4:11] == ["research", "-", "19", "53.5k tok", "9.6", "pending", "review/opus backoffice-api#2377"], rows["a7d0bfc5a24da8809"]
    assert rows["a4325dc144d1d4c34"][6:11] == ["-", "-", "-", "blocked", "stopped: parent ended; verify/opus r3"], rows["a4325dc144d1d4c34"]
    assert rows["a000000000000000d"][4] == "other:general-purpose" and rows["a000000000000000d"][7] == "0.9k tok", rows["a000000000000000d"]
    assert "blr8q3w91" not in rows
    # Second Stop on the same transcript (and the copied notice rows): nothing new.
    assert stub(p, "3b95c05c", ledger, agents) == (0, 3)
    # 544a0e15 shape: three background launches (two with no run_in_background) whose notices land mid-turn only -> 3 rows.
    mid = [typed]
    for i, (agent, lane, inp) in enumerate((("aaa12c07a1b77286d", "implement", {}), ("abe399f41259c90c8", "implement", {}),
                                            ("a26a5f31ac57122b5", "research", {"run_in_background": True}))):
        mid += [use(f"m{i}", subagent_type=lane, description=f"{lane} {i}", **inp),
                result(f"m{i}", agentId=agent, isAsync=True, status="async_launched", resolvedModel="claude-opus-5-5", description=f"{lane} {i}")]
        mid += notice(agent, "completed", "<usage><subagent_tokens>67131</subagent_tokens><tool_uses>22</tool_uses><duration_ms>198123</duration_ms></usage>\n")
    mid_ledger = os.path.join(tmp, "mid-turn.tsv")
    assert stub(transcript("mid-turn", mid), "544a0e15", mid_ledger, agents) == (3, 3)
    assert all(ln.split("\t")[6:10] == ["22", "67.1k tok", "3.3", "pending"] for ln in read_rows(mid_ledger)[1:]), read_rows(mid_ledger)
    # Scheduled session: rows stay pending with the note.
    sched = transcript("sched", [entry(type="user", message={"role": "user", "content": "<scheduled-task name=\"pr-review\"> automated run"})] + fg)
    assert agents_in(sched, agents)["aa8a02b4475f1121f"]["note"].startswith("scheduled, unjudged; verify/opus")
    # --outcome judges a pending row in place; unknown id and unjudged values are errors.
    new = set_outcome(ledger, "aa8a02b4475f1121f", "correct", "s1-s7 pass")
    assert new.split("\t")[9:11] == ["correct", "s1-s7 pass"] and len(read_rows(ledger)) == 5
    assert set_outcome(ledger, "a7d0bfc5a24da8809", "partial").split("\t")[10] == "review/opus backoffice-api#2377"
    assert stub(p, "3b95c05c", ledger, agents) == (0, 1)
    for bad in (("nope", "correct"), ("aa8a02b4475f1121f", "pending"), ("aa8a02b4475f1121f", "ok")):
        try:
            set_outcome(ledger, *bad)
            raise AssertionError(f"accepted {bad}")
        except ValueError:
            pass
    # Same-turn judgment (72b7e716 11-26 16:04): one hand-back, no row yet -> stub, then judge; an id the transcript lacks stays rejected.
    fresh = os.path.join(tmp, "fresh.tsv")
    one = transcript("same-turn", fg)
    assert judge(fresh, "aa8a02b4475f1121f", "correct", transcript=one, agents_dir=agents).split("\t")[9] == "correct"
    assert len(read_rows(fresh)) == 2, read_rows(fresh)
    try:
        judge(fresh, "a00000000000000ff", "correct", transcript=one, agents_dir=agents)
        raise AssertionError("judged an id the transcript lacks")
    except ValueError as e:
        assert "no recent transcript" in str(e), e
    import shutil
    shutil.rmtree(tmp)
    print("ledger-append selftest ok")


def main():
    a = parser().parse_args()
    path = a.ledger or ledger_path()
    try:
        if a.stub:
            if not a.session:
                raise ValueError("--stub needs --session")
            added, pending = stub(a.stub, a.session, path)
            print(f"+{added} stub rows, {pending} pending outcome")
            return
        if a.outcome and len(a.outcome) == 2:
            print(judge(path, a.outcome[0], a.outcome[1], a.note, a.transcript))
            return
        missing = [n for n in ("session", "agent", "lane", "weight", "turns", "cost", "wall", "outcome") if not getattr(a, n)]
        if missing:
            raise ValueError("a row needs --" + " --".join(missing))
        a.outcome = a.outcome[0]
        a.note = a.note or "-"
        line = row(a)
        append(line, path)
    except ValueError as e:
        print(f"ledger-append: rejected — {e}", file=sys.stderr)
        sys.exit(2)
    print(f"appended to {path}:\n{line}")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        main()
