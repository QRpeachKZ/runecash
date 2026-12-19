---
name: handover
description: "Write the handover a fresh session starts from: objective, what is true now, evidence actually obtained, what is left, open decisions and next concrete action, reconciled with disk first. Use for 'handover', 'передай контекст', 'хендовер', or names handover."
---

# Handover — what the next session starts from

**Write the one note the next session reads first.** The session is ending, or its context is; work continues tomorrow, in a fresh session, or with another agent. Start that session from what is true rather than what this session remembers.

## Steps

### 1. Reconcile with reality first

**Check what this session believes against reality before writing a word.**

- **Check the disk and name uncommitted work as uncommitted.** Read `git status`, the branch, commits made this session, worktrees (`git worktree list`), and files the work touched.
- **Check every background job, server, watcher and build this session started.** Each is still running, finished with its exit code read from its log, or gone. Name how to stop running processes.
- **Correct project state files where the disk contradicts them.** Check `PLAN.md`, `docs/handover.md`, `docs/decisions.md` and code; correct those lines rather than copying stale claims.
- **Code and Git win over documentation.** If a doc disagrees with code, record the disagreement in the handover and in `docs/decisions.md`; do not silently rewrite intent.

**An inherited report is a claim, this session's own memory included.**

### 2. Write what the next session needs

Update `docs/handover.md` in place (rewritten each time; it says what is true now, not history):

| Section | Holds |
|---|---|
| Objective | what the work is for, in a line, and who asked |
| Where it stands | what is true now: built, committed, pushed, deployed, current stage; each said plainly |
| Evidence | what was actually run and observed: command, exit code, counts, verdict, log path. Not what was intended. Anything unverified says so |
| Left to do | in order, each small enough to start on |
| Open decisions | each with options, a recommendation, and whose decision it is (human/agent) |
| Where things are | branches, worktrees, files, logs, artifact paths, URLs, processes still running and how to stop them |
| Next action | one concrete first step: a command to run, a file to open. Never "continue" |

**Keep it short enough to stay true, preserving the evidence.** Evidence costs most to lose; restating a number from memory is how a wrong one reaches the owner. Include test/gate results and headless Rune artifact locations when relevant.

### 3. Protect secrets and keep scope

- **Name where secrets are kept without putting them in the handover.** No keys, tokens, passwords or connection strings. Only variable names and storage locations (for example "секреты VPS — в `.env` на VPS вне Git; имена см. `docs/variables.md`").
- Keep owner-only boundaries visible: what still needs human confirmation (secrets/`.env`, Docker deploy on VPS, production DB migrations, final acceptance of review findings).

### 4. Tell the owner how to start the next session

**End with the next session's starting line and anything left running.** For example: *«Прочитай `AGENTS.md`, `PLAN.md` и `docs/handover.md`; начни с раздела Next action.»* Mention any uncommitted files or running processes that must be handled first.

## How you can tell it worked

A fresh session given only `AGENTS.md`, `PLAN.md` and `docs/handover.md` can say what the work is for, what is verified and what is not, and run the next action without asking what happened.
