#!/usr/bin/env python3
"""UserPromptSubmit hook: inject a one-line terse-reply rule in the chat language.

The chat language is the language of the user's LAST TYPED message
(CLAUDE.md: "a message with no typed text keeps the language of the user's
last typed message"). So:
  typed, Thai present      -> Thai rule
  typed, Latin, >= 5 words -> English rule
  typed, short ("apply")   -> language of the last typed message that set one
                              (never flips the language), default Thai
  pasted block (resume prompt, report, start_session brief, <pasted_content>)
                           -> same lookup
  reply-button click (text = a label of the last wrap_up call; 2db114e5
  02:46 "2387 + 5040 + 3 approved" flipped a Thai session to English)
                           -> same lookup
  queued / injected (task-notification, hand-back, slash command, scheduled
  preamble, bash-input)    -> same lookup. Printing nothing here was the
                              2026-10-04..10 drift: 5 sessions answered in
                              English after a non-typed turn.
  headless (TSTACK_HEADLESS set, 2026-11-02 retro §3.1 b): nobody types, so
  when no typed message set a language the brief's language is the chat
  language instead of the Thai default (7e6a017a 15:10 answered Thai to an
  English brief "because the hook said so"; 3b95c05c 05:38 Vietnamese).
  Interactive sessions keep the Thai default (a start_session brief is
  English by rule and the user types Thai: 65dfad12).
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from prompt_source import has_thai, is_button, kind, last_typed_prompt  # noqa: E402

EXEMPT = (
    "Write in full as usual for: code, commits, PR text, files and artifacts, HANDOFF and resume prompts, "
    "exact error quotes, evidence (paths, line numbers, numbers with their source), safety warnings, "
    "and anything the user asks to have explained in full."
)
# Rule text = the pordee (full) and caveman skills' own rulesets, condensed; trial cut-over 2026-10-27.
THAI = (
    "Terse mode (Thai) — pordee full: respond terse like simple Thai. Keep technical English terms. "
    "Drop polite particles (ครับ, ค่ะ, นะคะ, นะครับ), hedging (อาจจะ, น่าจะ, จริงๆแล้ว), pleasantries (ได้เลยครับ, แน่นอน), "
    "filler and restating the question. Fragments OK. Short Thai synonyms (ดู not ตรวจสอบ, แก้ not ทำการแก้ไข, "
    "เพราะ not เนื่องจาก). Pattern: [ของ] [ทำ] [เหตุผล]. [ขั้นต่อ]. Full technical accuracy. "
    "Drop it for irreversible actions, order-critical steps, or when the user asks อะไรนะ / อธิบายชัดๆ. "
)
ENGLISH = (
    "Terse mode (English) — caveman: respond terse like smart caveman; all technical substance stays, only fluff dies. "
    "Drop articles, filler (just/really/basically/actually/simply), pleasantries, hedging and restating the question. "
    "Fragments OK. Short synonyms. Pattern: [thing] [action] [reason]. [next step]. "
    "Drop it for irreversible actions, order-critical steps, or when the user asks for clarification. "
)


def rule_for_typed(p: str) -> str:
    if has_thai(p):
        return THAI + EXEMPT
    if len(p.split()) < 5:
        return ""
    return ENGLISH + EXEMPT


def rule(prompt: str, transcript_path: str = "") -> str:
    k = kind(prompt)
    if k == "empty":
        return ""
    if k == "typed" and not (transcript_path and is_button(prompt, transcript_path)):
        out = rule_for_typed(prompt.strip())
        if out:
            return out
    # short typed / pasted / queued / injected: the chat language comes from the
    # last typed message that set one (printing nothing let d9fa9c24 drift to English after "apply").
    prev = last_typed_prompt(transcript_path, lambda c: kind(c) == "pasted" or bool(rule_for_typed(c.strip()))) if transcript_path else ""
    if prev and kind(prev) == "typed":
        return rule_for_typed(prev.strip())
    if os.environ.get("TSTACK_HEADLESS"):
        return (THAI if has_thai(prev or prompt) else ENGLISH) + EXEMPT
    return THAI + EXEMPT


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        import tempfile
        assert rule("แก้ตรงนี้หน่อย").startswith("Terse mode (Thai)")
        assert rule("apply ทั้งสองข้อ").startswith("Terse mode (Thai)")
        assert rule("please explain why this hook fails on resume").startswith("Terse mode (English)")
        assert rule("  ") == ""
        # d9fa9c24 2026-10-12 08:53Z: bare "apply" with no history -> default Thai, never silence.
        assert rule("apply").startswith("Terse mode (Thai)")
        # dcdc87e4 2026-10-15 12:16Z: a short Thai prompt stays Thai.
        assert rule("ผมเปิด + login แล้วคุณเห็นมั้ยนะ").startswith("Terse mode (Thai)")
        # Non-typed turns inherit the last typed language from the transcript.
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as t:
            for c in ["ขอ verify ที่นี่", "<task-notification>x</task-notification>"]:
                t.write(json.dumps({"type": "user", "message": {"role": "user", "content": c}}) + "\n")
            t.write(json.dumps({"type": "user", "isMeta": True, "message": {"role": "user", "content": [{"type": "text", "text": "Base directory for this skill: /x"}]}}) + "\n")
            path = t.name
        # c1025ec5 l.1668: task-notification after a Thai turn -> Thai, not "Terse mode (English)".
        assert rule("<task-notification>\n<task-id>a</task-id>", path).startswith("Terse mode (Thai)")
        # dc0563a7 02:54: slash command after Thai -> Thai.
        assert rule("<command-message>pr-review</command-message> <command-name>/pr-review</command-name>", path).startswith("Terse mode (Thai)")
        # 19078ecf 20:57 / 62a527c1 10:04: pasted English resume prompt -> Thai (last typed was Thai).
        resume = "# Resume: exit-survey\n\n" + ("Read ~/.claude/handoffs/exit-survey/HANDOFF.md first.\n" * 8)
        assert rule(resume, path).startswith("Terse mode (Thai)")
        # 7159add6 03:04: scheduled preamble with no typed history -> default Thai.
        assert rule("<scheduled-task name=\"sprint-workflow-review\"> This is an automated run", "/nonexistent").startswith("Terse mode (Thai)")
        # d9fa9c24: "apply" after a Thai turn -> Thai.
        assert rule("apply", path).startswith("Terse mode (Thai)")
        # c47845a0 2026-10-15 21:40Z: a 392-char English <pasted_content> after Thai -> Thai (was typed -> English).
        decisions = ('\n\n<pasted_content id="6232">\n# Re: CES-5850 — English labels for the new columns\n\n## Decisions\n'
                     "1. [B] Which naming for the 3 table columns?\n   → **handed_off / pulled_away / closed_holding** _(not answered; suggestion kept)_\n"
                     '</pasted_content id="6232">\n')
        assert rule(decisions, path).startswith("Terse mode (Thai)")
        # 65dfad12 2026-10-17 11:16Z: an English start_session brief as the first message -> default Thai,
        # and as history it never sets English.
        brief = ("Background (from the session that started this one):\nFiles Vault (repo folder file-vault-web-app under this "
                 "project root; Next.js 16 App Router, React 19, shadcn/ui, Tailwind 4, pnpm) is getting a CamScanner-style scanner")
        assert rule(brief, "/nonexistent").startswith("Terse mode (Thai)")
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as t:
            t.write(json.dumps({"type": "user", "message": {"role": "user", "content": brief}}) + "\n")
            only_pasted = t.name
        assert rule("<task-notification>x</task-notification>", only_pasted).startswith("Terse mode (Thai)")
        # Headless: the same English brief, as the first turn and as history, sets English; a Thai brief stays Thai.
        os.environ["TSTACK_HEADLESS"] = "1"
        assert rule(brief, "/nonexistent").startswith("Terse mode (English)")
        assert rule("<task-notification>x</task-notification>", only_pasted).startswith("Terse mode (English)")
        assert rule('<pasted_content id="1">\nอ่าน HANDOFF ก่อน แล้วทำ item 1\n</pasted_content id="1">', "/nonexistent").startswith("Terse mode (Thai)")
        del os.environ["TSTACK_HEADLESS"]
        os.unlink(only_pasted)
        # A typed English sentence still gets English (the mirror rule).
        assert rule("this fix seem was fixed only single places, but what I want is component fixing").startswith("Terse mode (English)")
        # 2db114e5 02:46: clicking the English reply button "2387 + 5040 + 3 approved" after Thai turns -> Thai.
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "mcp__ccd_turn__wrap_up",
                                "input": {"recap": "x", "actions": [{"label": "2387 + 5040 + 3 approved"}]}}]}}) + "\n")
        assert rule("2387 + 5040 + 3 approved", path).startswith("Terse mode (Thai)")
        assert rule("please review the other two PRs as well", path).startswith("Terse mode (English)")
        os.unlink(path)
        print("terse-by-lang selftest ok")
        sys.exit(0)
    try:
        d = json.load(sys.stdin)
        out = rule(d.get("prompt") or "", d.get("transcript_path") or "")
    except Exception:
        out = ""
    if out:
        print(out)
