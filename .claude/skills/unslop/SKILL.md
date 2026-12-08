---
name: unslop
description: Sai's writing rules for comments, docstrings, docs, reports, commit and PR text, and UI copy. Use when writing or reviewing any of these, and before a push. Runs scripts/prose_check.py for the mechanical rules, then reads the changed prose for the rest.
---

# Writing rules (Sai)

Sai's own version of the unslop rules, adapted from pstack's `unslop` skill
(MIT; original by Lauren Tan, Claude Code port by Michael Denyer). Rule
numbers match pstack's, so a finding `unslop/13` points at rule 13 here.

## When

- While writing: every comment, docstring, doc, report, commit message, PR
  description and UI string follows these rules as it is written.
- Before review: run `python scripts/prose_check.py --diff main`, fix what it
  prints, then read the prose the change added against the judgment rules
  below. `pytest -m quick` runs the same checker on the whole repository.

## Checked by scripts/prose_check.py

- **13. No em dash between words.** End the sentence or use a comma. In
  Chinese use 「，」. A dash standing alone as a symbol (`| — |`, `「—」`, an
  empty-value marker in code) is fine.
- **19. Straight quotes.** `"` and `'` in English; 「」 and 『』 in Chinese.
- **16. A bold label before prose ends with a period.** `**Promise.** Sai
  never resends it.`, not `**Promise:** Sai never resends it.` A field with a
  value stays as it is: `**日期：** 2026-11-22`.
- **17. Sentence-case headings.** `## Reading the atlas`, not `## Reading The Atlas`.
- **18. No decorative emoji** in headings and list items.
- **7, 8, 23, 31. Plain words.** use (not `utilize`, `leverage`), help (not
  `facilitate`), is (not `serves as`, `stands as`), also (not `additionally`),
  to (not `in order to`), many (not `numerous`); no `delve`, `crucial`,
  `pivotal`, `seamless`, `至關重要`, `賦能`, `無縫`, `全方位`, `值得注意的是`,
  `總而言之`. The full list is `VOCAB` in the script.

A line that has to keep a flagged character, such as a comment about curly
quotes or a quoted request, carries `unslop: ignore` in a comment.

## Judgment rules (no script checks these)

- **27. Say what it does.** Name the mechanism or the number: "a column
  rename fails the build", not "types that follow your schema". If a sentence
  could appear unchanged in another project's docs, cut it.
- **28. One idea per sentence.** If the reader has to backtrack, split it.
  English only. Chinese follows `review-gates`.
- **29. Active voice.** "the loader parses the file", not "the file is parsed".
- **30. Cut adverbs.** "is fast" or the number, not "runs quickly".
- **32. No mannered prose.** No aphorisms, no personified code ("the plan
  holds it"), no figurative verbs ("rides along").
- **33. Whole sentences.** No arrows or verbless fragments in prose:
  "The parser rejects a bad date and exits with code 2", not
  "bad date → exit 2". Arrows in a diagram or a flow table are fine.
- **10. No forced groups of three; 11. one name per thing; 14. a colon only
  before a list or an example; 15. bold only where it helps the eye.**
- **3, 5, 9, 12, 20, 22, 24, 25, 26.** No "-ing" tails ("ensuring ...",
  "highlighting ..."), no vague attributions ("experts say"), no "not just X
  but Y", no false ranges, no chatbot phrases, no flattery, no stacked hedges,
  no generic conclusions, no metaphor nouns (substrate, north star, flywheel).

## Comments

A comment says the why the code cannot show. Keep it one or two lines.
Ticket IDs are fine when a reader needs the history; a narration of what the
next lines do is not.

## Chinese

Full-width punctuation (，。：；「」), 、 between list items, no space after
。：, Taiwan terms (see `docs/handbook/glossary.md`).
