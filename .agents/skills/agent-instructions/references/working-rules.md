# Working rules — the discipline every RuneCash session carries

`AGENTS.md` carries a short list of working rules: how the agent reads, reports, commits and comments. Each below has its reason and, where it came from an incident, its receipt.

## Read the instruction file before the first plan

The plan is where an unread rule does its damage: a plan built without the invariants, contracts or done-when is rebuilt later. For RuneCash, any plan touching data or sync names the affected invariants (`UUIDv7`, `amount_minor > 0`, 2-level categories, per-currency reports, `origin`/token binding, default `confirmed`) and the contracts it must keep passing.

## No play-by-play

Plan, build, summarize once. Narration spends the owner's attention on progress instead of on decisions that need them, and buries the one line that matters. Status lines only when blocked or when a run will take long.

## Apply defaults; record the owner's choices

Use skill defaults without a questionnaire. Ask when a choice needs an owner-only fact, when a builder/reviewer model named in `AGENTS.md` Model Routing is unavailable and no fallback is recorded, or before anything irreversible/outward-facing. Record standing departures once in `AGENTS.md` or `docs/decisions.md`, so another agent can find them. Reviewers always have a fallback; a review round is never skipped.

## Commit messages go through a heredoc

`git commit -F -` with a heredoc, never `git commit -m "…"`.

- **Reason:** commit messages are full of backticked identifiers, and a backtick inside `-m` is command substitution: the shell runs the word and replaces it with its output, usually nothing. The text is deleted **silently**, nothing warns you, and the message cannot be fixed after a push without rewriting history.
- **The same trap, elsewhere:** a file generated through a shell into an interpreter is rewritten the same way. Read the bytes it produced.

```bash
git commit -F - <<'EOF'
Fix `origin` binding for MCP write tools
EOF
```

The quoted delimiter (`'EOF'`) is what stops the shell from expanding anything inside.

## A fix that carries an exclusion says why the excluded case does not need it

When a fix carves out a case, the comment must say why that case does not need the fix. A comment that describes the bug being fixed leaves the carve-out invisible to everyone who reads it afterwards — including the next pass over the same bug. That sentence is the thing a later reader can check and find false.

## A comment stating an invariant protects only the file it is in

A comment that states an invariant about a value — *never sum across currencies*, *never accept client-supplied origin* — protects only the file it is written in. List every route that can receive the value and check each one, because the comment cannot. Keep not-found or refusal semantics consistent where the contract requires it.

## When a flag's meaning widens, rename it to what it does

A prop or field named for one reason (`busy`) becomes a sentence the next reader has to decode at the second call site. Name the behavior (`undismissable`) and keep each call site's reason in a comment.

## When the instruction file is silent, the skills' defaults apply; past them, decide and say so

The skills' defaults cover what neither section of the file does; the agent decides what they don't cover either, and says what it decided in the summary, so the owner can correct it and the file can learn it. **When a library's default conflicts with `AGENTS.md`, the file wins** — vendored skills and quickstarts teach their own defaults, and the file is where the product's choices against them are written.

## A doc that disagrees with code you did not change is reported, not resolved

State it in the summary and let the owner decide which side moves. Code and Git are truth about current behavior, but deciding whether the doc's intent is right is the owner's call. At a release, the read-only docs check (`.agents/skills/document-app/SKILL.md` in check mode and `.agents/skills/intended-vs-implemented/SKILL.md`) lists mismatches and writes nothing.

## Tests and docs are part of the change

A bug fix lands with a regression test that fails on the broken behaviour and passes with the fix. Any other behaviour change lands with the tests the test rules ask for, in the harness whose *Runs* column says where it runs — in `just gate`, outside it, or by hand — and the summary says which. Every change updates the doc lines it made false. Apply `.agents/skills/test-harness/SKILL.md`.

## Rules that belong to other skills, which `AGENTS.md` still names in a line

- **Read the exit code from the log, never the notification** — a background wrapper can report exit 0 while the command inside it failed (`test-harness`).
- **An inherited report is a claim, not evidence** — re-run the gate yourself before repeating a count, and take a release's subject from git, not prose (`release-gate`, `independent-review`).
- **The coverage map is written by whoever ran the gate, by nobody else** (`test-harness`).
- **The session that wrote the code never clears it.** Get a fresh independent review before every deploying push and release. Use a clean session without builder context, preferably another model family; `.agents/skills/independent-review/SKILL.md` defines the bar and `release-gate` the checks and wording exception. Keep stage commits local or on a non-deploying branch until the phase clears.
- **If a delegation brief would be nearly as long as the diff, write the diff** (`.agents/skills/delegation/SKILL.md`).
- **Before handing the owner a task, do every part of it you can** — through an available tool or key you hold — and pass up only what needs a person: a dashboard-only click, a secret, money, taste. A delegate's "commands for the owner" are a claim about who can run them (`delegation`).
- **A generated secret is generated, written to its intended secret store (never committed), and named in the summary**, never left as an empty placeholder nobody can look up.
- **Secrets, `.env`, VPS Docker deploy, production DB migrations and final acceptance of review findings are human-confirmed boundaries** (`AGENTS.md` § 6).
