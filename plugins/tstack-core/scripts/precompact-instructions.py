#!/usr/bin/env python3
"""PreCompact hook (auto + manual): stdout becomes instructions for the compaction summary.

2026-12-04 retro, decision C: a summary dropped "backoffice-api .env points at the local DB"
(session d505bd24, re-learned four hours later) and direction was lost after compactions.
"""
import sys

INSTRUCTIONS = """In the summary, keep these four sections under their own headings, even when one is empty (write "none"):
## Open hypotheses
What is suspected but not yet proved, with the evidence for and against each.
## Rejected options
Every option considered and dropped, with the reason it was dropped.
## Next step and direction
The intended next action and the goal it serves, in the user's own words where they gave them.
## Environment facts
Facts found along the way: which database an env file points at (host:port/dbname), ports, tunnels, worktree paths, running servers, test-row ids.
Quote ids, paths, commit SHAs and numbers exactly."""

if __name__ == "__main__":
    if "--selftest" in sys.argv:
        assert len(INSTRUCTIONS) < 10_000
        for h in ("## Open hypotheses", "## Rejected options", "## Next step and direction", "## Environment facts"):
            assert h in INSTRUCTIONS, h
        print("precompact-instructions selftest ok")
        sys.exit(0)
    print(INSTRUCTIONS)
