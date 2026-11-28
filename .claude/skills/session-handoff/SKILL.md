---
name: session-handoff
description: Start-of-session and end-of-session routine for this multi-session project. Use at the START of every new Claude Code session (to load state from docs/PROGRESS.md and docs/DECISIONS.md), whenever the user says "wrap up", "handoff", "end session", "save progress" or "new session", and before context gets long. Keeps work continuous across sessions without relying on chat history.
---

# Session handoff

This project is built across many short Claude Code sessions to avoid context rot. **Chat history is not the source of truth; the files are.**

| File | Holds | Update when |
|---|---|---|
| `docs/PROGRESS.md` | Current state, what's done, what's next, open questions, blockers | End of every session (rewrite it, don't just append) |
| `docs/DECISIONS.md` | Numbered design decisions: context, decision, alternatives, trade-off, production change | Whenever a decision is made or reversed |
| `docs/TRADEOFFS.md` | Each choice: gained / gave up / revisit when, plus production improvements. This becomes the write-up's trade-offs section. | Whenever a decision is added or changes |
| `CLAUDE.md` | Stable project conventions and pointers | Rarely |
| `.claude/skills/*` | Reusable how-tos (`foo-env`, `foo-data-map`, ...) | When you learn a reusable procedure or gotcha |

## Start of session

1. Read `docs/PROGRESS.md` fully, then the **at-a-glance tables** at the top of `docs/DECISIONS.md`. Read a decision in full only if your task touches it.
   - Sub-agents: brief them from the `docs/WORKSTREAMS.md` template; name the D/T entries and skills to read, and don't paste whole docs.
2. Check the stack is up (see the `foo-env` skill's health command) if the task needs it.
3. In 3 to 5 lines, tell the user what you understand the current state and next step to be, and confirm before doing big work. Don't re-open decisions marked **Accepted** unless the user asks.

## End of session (or when the user asks to hand off)

1. **Rewrite `docs/PROGRESS.md`** using the template below. Keep it under ~80 lines; it's read in full every session.
2. **Update `docs/DECISIONS.md`:** add new decisions with the next number; **keep IDs stable** (skills and notes refer to them); update the **at-a-glance status table** at the top whenever a status changes; mark reversed ones `Superseded by D-NN` or `On hold` rather than deleting them.
3. **Update or create skills** for any reusable procedure or gotcha found this session (e.g. how to run tests, configure the Agents plugin), and **fix any skill facts the session made stale** (versions, counts, decision numbers). Skills hold *how*, DECISIONS holds *why*, PROGRESS holds *where we are*.
4. Give the user a **"For your notes"** block: 3 to 8 short bullets they can put in their own `notes.md` in their own words. **Don't write into `notes.md` yourself.** The user prepares for an interview that covers **a demo of the system, the architecture, the trade-offs and improvements**, so pick bullets for that: what was built or decided and why, the trade-off in one line, surprises or findings worth telling, demo moments, and improvement ideas.
5. Give the user a **ready-to-paste opening prompt** for the next session, e.g.:
   > Use the session-handoff skill to load state, then continue with: <next step from PROGRESS.md>.

## PROGRESS.md template

```markdown
# Progress
_Last updated: <date> · session <n>_

## Current state
<2 to 4 sentences: what exists and works right now>

## Done
- <bullets, newest first; link files>

## Next (in order)
1. <concrete next step>

## Open questions for the user
- <only things blocked on the user>

## Gotchas found
- <short; promote to a skill if reusable>
```
