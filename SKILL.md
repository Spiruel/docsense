---
name: docsense
description: Write and verify clear, low-cognitive-load technical documentation and docstrings grounded in psycholinguistics (arXiv:2610.29162). Use whenever creating, editing, or reviewing READMEs, guides, architecture docs, or public API docstrings, or when asked to audit documentation quality.
---

# DocSense — Documentation Standard & Gate

Write documentation that another developer can read quickly and act on without re-reading. Do not optimise for short word counts or high token density.

## Why these rules exist

Clark, Martin & Mahowald ([arXiv:2610.29162](https://arxiv.org/abs/2610.29162)) show that LLMs often compress prose into structures that strain human working memory. These include long dependency spans, stacked noun compounds, omitted relative pronouns, denominal verbs, and inanimate subjects paired with animate verbs. Penalising word count alone makes this compression worse. Good technical docs can be long when the domain is complex—every sentence just needs to parse cleanly.

## Writing rules

- **Keep sentences direct.** Aim for ~14–18 words on average and split sentences over 32 words. Explain one idea per sentence.
- **Avoid centre-embedded clauses.** Put conditions and asides in their own sentence instead of nesting them mid-sentence.
- **Unpack stacked noun compounds.** Avoid 4+ word chains like `incoming data representation transformation pipeline`. Write `the pipeline that converts incoming records`.
- **Keep object relative pronouns explicit.** Write `the files that the service reads`, not `the files the service reads`.
- **Replace denominal verbs with plain actions.** Prefer `shows` or `removes` over verbed nouns like `surfaces` or `sunsets`.
- **Use concrete subjects and plain verbs.** Avoid personifying code like `the config expects` or `the pipeline decides`. Skip vague words such as `utilizes`, `comprehensive`, `seamless`, `robust`, `orchestrates`, and `delves into`.
- **Keep paragraphs scannable.** Break paragraphs over ~100 words into shorter paragraphs, tables, or bullet lists.
- **Skip throat-clearing.** Delete `In this section, we will discuss...` and `Please note that...`.

## Code contracts

Treat documentation as a contract implied by the code:

- **Explain why, not just what.** Skip docstrings that merely restate the function name (`def get_user(): """Get the user."""`).
- **Write docstrings for complex public APIs.** When a public function has branching logic, 3+ parameters, I/O side effects, or explicit `raise` paths, document its inputs, return value, side effects, and errors.
- **Keep signatures synced.** Update the docstring whenever you add, rename, or remove parameters.
- **Prefer runnable examples** over abstract descriptions.
- **Link instead of copying.** Point to the canonical guide rather than duplicating paragraphs across files.
- **Never invent behaviour** to make docs sound more complete.

## Quality gate workflow

Before finishing any task that touches docs or public APIs:

1. Run DocSense on your changes:
   ```bash
   uvx docsense check --diff origin/main --strict-links
   ```
   (or `uvx docsense check <path> --strict-links`).
2. Fix all `ERR` findings (broken links, stale parameters, severely overloaded sentences) and high-impact `WARN` findings.
3. Re-read your edits to confirm no technical detail, edge case, or constraint was lost.
4. Report the before/after score and note any intentional exceptions.
