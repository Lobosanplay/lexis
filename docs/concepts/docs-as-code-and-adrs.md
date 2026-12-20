# Concept: docs as code, ADRs and keeping documentation honest

- **First used in:** issue #9 · `docs/`, `tests/contract/test_docs.py`, AGENTS.md §8

## In one sentence

Documentation lives in the repo next to the code, goes through the same PRs and reviews, and is
checked by tests, so it changes when the system changes instead of quietly going stale.

## The problem it solves

Wikis and Google Docs drift: nobody reviews them, links rot, and six months later nobody knows *why*
the system is the way it is. The "why" is the most expensive knowledge to lose, because the code
only shows the *what*.

## How it works

**Docs as code**

- Markdown in git: versioned, diffable, and reviewed in the same PR as the change it describes.
- The PR template's docs checklist makes "which docs did this change touch?" part of every review.
- Automated checks catch the mechanical failures: dead links, unindexed pages, missing sections.

**Architecture Decision Records (ADRs)**: short documents that capture one decision:

| Section | Question it answers |
| --- | --- |
| Context | What forced a decision? What were the constraints? |
| Decision | What did we choose, stated plainly? |
| Alternatives | What else was considered, and why was it rejected? |
| Consequences | What gets easier or harder now; what must we watch for? |

Key rule: **ADRs are immutable history**. When a decision changes, write a new ADR that *amends* or
*supersedes* the old one and update the old one's status. Never rewrite or delete it. The record of
what we believed then, and why, is the point (Lexis: ADR 0005 is amended by 0008).

**The other record types** each answer a different question:

| Type | Answers |
| --- | --- |
| Concept | What is this technique and how do I explain it? |
| Bug record | What broke, *why*, and what stops it happening again? |
| Feature doc | How does this endpoint behave, and what are its limits? |
| Runbook | What exactly do I type when X happens? |
| Devlog | What happened today, including mistakes? |

## How Lexis uses it

`tests/contract/test_docs.py` runs in CI's `test` job (41 checks at the time of writing):

| Rule (AGENTS.md §8) | Check | Seen red by |
| --- | --- | --- |
| Index every doc | every non-template doc is linked from `docs/README.md` | deleting an index line |
| Link both ways | every relative link in root and `docs/` Markdown resolves | a one-letter typo in a link |
| Never renumber | ADR and bug numbers are 1..N without gaps or duplicates | adding `0010` after `0008` |
| Root cause required | bug records contain Symptom, How to reproduce, Root cause, Fix, Regression test, Prevention | renaming "Root cause" |
| Decisions have a state | each ADR has a valid `Status:` line | status `maybe` |

Links inside code blocks are ignored, since examples may contain link-like text.

The review in issue #9 compared the templates with the ~25 real docs written during M0: ADRs needed an
"Amends" field, bug records a "Resolution" for upstream issues, devlogs per-issue sections, and runbooks
had no template at all. All four were added.

## Pitfalls

- Tests check *structure*, not *truth*. A bug record can have a "Root cause" heading and a wrong cause.
  Review is still needed.
- Writing docs at the end of a project, from memory. Write them in the same PR, while the details
  (exact error text) are fresh.
- Editing an old ADR to match today's decision erases the history ADRs exist to keep.
- Over-documenting the obvious. Document decisions, surprises and procedures, not every line.

## Interview check

- *What is an ADR, and why keep them?* A short record of one architectural decision with its context,
  alternatives and consequences; it preserves the *why* that the code can't show.
- *What happens to an ADR when the decision changes?* It's superseded by a new ADR; the old one stays,
  marked superseded.
- *How do you stop docs going stale?* Keep them in the repo, require them in PR review, and test what
  can be tested (links, structure, indexes).

## Further reading

- Michael Nygard, "Documenting Architecture Decisions": https://cognitect.com/blog/2011/11/15/documenting-architecture-decisions
- ADR GitHub organisation (templates and tools): https://adr.github.io/
- Write the Docs, Docs as Code: https://www.writethedocs.org/guide/docs-as-code/
