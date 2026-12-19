# Lexis knowledge base

This folder is the project's technical memory. The rules are in [AGENTS.md §8](../AGENTS.md#8-knowledge-recording-rule-document-everything).

| Section | What lives there |
| --- | --- |
| [adr/](adr/) | Architecture Decision Records: what we decided, why, alternatives |
| [bugs/](bugs/) | Every bug: symptom, root cause, fix, regression test, prevention |
| [features/](features/) | How each feature/endpoint behaves, its contract and its limits |
| [concepts/](concepts/) | Learning notes: techniques explained the first time they're used |
| [models/](models/) | Model cards: data, metrics, limits, bias |
| [runbooks/](runbooks/) | Step-by-step operational procedures |
| [devlog/](devlog/) | Per-session log: done, learned, blocked, next |

## Index

### ADRs
- [0001: Initial technology stack](adr/0001-initial-technology-stack.md)
- [0002: Lint rule set, type-checking strictness and import-boundary enforcement](adr/0002-lint-rules-and-import-boundary.md)
- [0003: Testing conventions](adr/0003-testing-conventions.md)
- [0004: Git hooks with pre-commit, split by stage](adr/0004-git-hooks-and-stages.md)
- [0005: CI design (GitHub Actions)](adr/0005-ci-design.md)

### Bugs
_None yet._

### Features
_None yet._

### Concepts
- [uv, lockfiles, dependency groups and the src layout](concepts/uv-and-lockfiles.md)
- [Static typing and linting (ruff + pyright strict)](concepts/static-typing-and-linting.md)
- [TDD, the test pyramid, async tests and coverage](concepts/tdd-and-test-pyramid.md)
- [Git hooks, pre-commit and secret scanning](concepts/pre-commit-and-secret-scanning.md)
- [Continuous integration with GitHub Actions](concepts/continuous-integration.md)

### Models
_None yet._

### Runbooks
- [A CI check failed](runbooks/ci-failures.md)

### Devlog
- [2026-12-18: project kickoff](devlog/2026-12-18.md)
- [2026-12-19: issue #1, uv project init](devlog/2026-12-19.md) (also issue #2, ruff + pyright, issue #3, pytest + coverage, issue #4, pre-commit, and issue #5, CI)
