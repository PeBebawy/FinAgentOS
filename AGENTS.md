# AGENTS.md — FinAgentOS development rules

Persistent rules for every contributor and every automated agent working in this
repository. They are binding. When a rule conflicts with convenience, the rule
wins.

## Ground rules

1. **Read the documentation first.** Before implementing a feature, read the
   relevant sections of `docs/ARCHITECTURE.md` and, where needed, `docs/PRD.md`.
   Do not implement from memory or from a summary of the design.
2. **Small, independently testable changes.** One concern per change, with a
   test that fails before the change and passes after it.
3. **Never fabricate.** Do not claim a test, benchmark, measurement or feature
   works unless it was actually executed and the real output is shown. An
   acceptance criterion that was not run is reported as **NOT RUN**.
4. **Stop and report.** If the same problem fails twice, report the blocker with
   the exact command and error instead of entering a self-correction loop.
5. **Incremental file operations.** Create or modify files one at a time; never
   bulk-overwrite files that already contain work.

## Financial correctness

6. **Deterministic calculations.** The same inputs always produce the same
   outputs, on every OS and Python version. No wall-clock, randomness or
   hash-order dependence in a computed artefact.
7. **No binary floating point for authoritative money.** Use `decimal.Decimal`
   with an explicit context precision, or integer minor units. Binary floats
   (`float`) are not allowed in financial calculations. `Decimal` serialises as
   a canonical decimal *string*, never as a JSON float.
8. **One producer of numbers.** The kernel is the only component that computes a
   financial value. CLI, API, UI and agent read its output; they never
   recompute it.
9. **Rounding only at boundaries.** Round at presentation and export, never
   mid-computation.

## AI and trust boundaries

10. **AI output is never authoritative.** Model output is a draft claim, never a
    financial fact. Every numeric statement must pass semantic verification
    against the kernel before it reaches a user.
11. **No live AI integration** before complete semantic verification is
    implemented and tested. Provider calls are skipped by default in CI.
12. **The agent sits outside the trust boundary.** It has no import path to the
    write API, no shell, no subprocess, and no network of its own except the
    sanctioned provider adapter.

## Security and data

13. **Never expose credentials.** No API keys, tokens, passwords or
    credential-shaped strings in source, tests, fixtures, logs or committed
    artefacts. Secrets are read from the environment at runtime only.
14. **No confidential employer data.** Only synthetic, self-generated demo and
    test data may be committed.
15. **No external infrastructure without owner approval.** No cloud resources,
    hosted services, databases or third-party accounts.

## Environment and tooling

16. **Python 3.11 is the project interpreter.**
    `C:\Users\pebeb\AppData\Local\Programs\Python\Python311\python.exe`.
    The project venv lives at `C:\FinAgentOS\.venv`. The `python`/`python3` on
    PATH resolve to 3.14 and must not be used for this project.
17. **Never modify the Hermes installation** (skills, plugins, cron, memories,
    profiles) as part of project work.
18. **Do not commit or push.** Never create a remote repository, never
    `git push`, never publish to PyPI. Prepare and hand over; the owner
    decides what leaves the machine.
19. **No destructive Git commands.** No `git reset --hard`, `git clean -fd`,
    `git checkout --`, `git rebase` on shared history, or force pushes.
20. **Respect milestone boundaries.** Implement only the milestone in scope
    (e.g. B0 does not include B1).

## Definition of done

A change is done when: the code is written, the tests exist and pass, ruff
and mypy are clean, the documentation that describes it is updated, and the
completion report states what was actually executed — with **PASS / FAIL /
NOT RUN** per acceptance check and real tool output, never a claim.
