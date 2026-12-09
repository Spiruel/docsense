# Metrics and Rules

DocSense measures human comprehension load rather than acting as an AI detector. Every report prints raw metrics alongside a 100-point score across four dimensions.

## The six psycholinguistic signals

Grounded in [*Why is AI-generated language so hard to understand?*](https://arxiv.org/abs/2610.29162), Readability (30 points) tracks six working-memory signals:

| Signal | What it measures | Why it matters |
| --- | --- | --- |
| **Norm. dependency distance** | Mean dependency distance divided by expected distance for the sentence length (`~1.0` is normal English). | Isolates tangled, centre-embedded word order from legitimate sentence length. |
| **Stacked noun compounds** | Chains of 4+ consecutive nominal modifiers (`DS103`). | Forces readers to unpack compressed relationships in working memory. |
| **Reduced object relatives** | Object-extracted clauses missing `that` or `which` (`DS104`). | Causes garden-path re-parsing when argument roles collide. |
| **Denominal verbs** | Nouns verbed into dense predicates like `surfaces` or `sunsets` (`DS109`). | Hides the concrete action behind compressed jargon. |
| **Inanimate-agent verbs** | System nouns paired with animate verbs like `config expects` or `pipeline decides` (`DS105`). | Creates vague argument-structure mismatches. |
| **Unusual n-gram ratio** | Share of adjacent content-word pairs outside common English and technical collocations. | Flags awkward word combinations that slow reading speed. |

## Scoring dimensions

- **Readability — 30 pts:** Tracks the six signals above, along with `p90` and `max` sentence length, repeated parentheticals, and paragraphs over 110 words.
- **Efficiency — 20 pts:** Flags filler intros, hedge words, vague wording (`DS106`), name-restating docstrings, and cross-file duplicates. Penalties scale with repo size so large repositories are not penalised unfairly.
- **Usefulness — 30 pts:** Checks docstring coverage on complex public Python functions, route handlers, Pydantic schemas, and environment variables. For Markdown, it checks headings, code examples, and modular page size.
- **Maintainability — 20 pts:** Catches stale parameter names in docstrings, broken local links or anchors, and outdated Python imports in Markdown examples.

## Rule reference

| Rule | Dimension | Meaning |
| --- | --- | --- |
| `DS101` | Readability | Sentence exceeds `max_sentence_words` (default 32). |
| `DS102` | Readability | Deeply nested sentence with high clause depth. |
| `DS103` | Readability | Stacked noun compound (4+ nominal modifiers). |
| `DS104` | Readability | Reduced object-relative clause missing `that`/`which`. |
| `DS105` | Readability | Inanimate subject paired with an animate verb. |
| `DS106` | Efficiency | Vague or abstract wording (`INFO` clarity hint). |
| `DS107` | Readability | Dense paragraph over 110 words. |
| `DS108` | Readability | Multiple parenthetical asides in one sentence. |
| `DS109` | Readability | Denominal verb in a verb position. |
| `DS201`–`DS204` | Efficiency | Filler intros, hedge words, redundant docstrings, cross-file duplicates. |
| `DS301`–`DS308` | Usefulness | Missing docstrings on complex symbols, missing param/raises/return docs, undocumented routes, env vars, or Pydantic schemas. |
| `DS401`–`DS404` | Maintainability | Stale param docs, broken local links, broken anchors, outdated Python imports in Markdown. |
