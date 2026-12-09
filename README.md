# DocSense

[![PyPI](https://img.shields.io/pypi/v/docsense)](https://pypi.org/project/docsense/)

DocSense checks whether your docs and docstrings are easy for another developer to read, trust, and act on. Install from [PyPI](https://pypi.org/project/docsense/) with `uvx docsense` or `uv tool install docsense`.

It measures human comprehension load using six psycholinguistic signals from [*Why is AI-generated language so hard to understand?*](https://arxiv.org/abs/2610.29162). It also checks that docstrings, links, and code examples stay aligned with your code.

## Common tasks

| I want to… | Run |
| --- | --- |
| Score a repo and see the worst issues | `uvx docsense scan .` |
| Gate CI or an AI coding agent | `uvx docsense check . --strict-links` |
| Check only files changed on my branch | `uvx docsense check --diff origin/main` |
| Compare two repos or files side by side | `uvx docsense compare ./repo-a ./repo-b --docs-only` |
| Preview safe plain-English rewrites | `uvx docsense fix README.md` |
| Test if a doc answers code-derived questions | `uvx docsense eval app.py README.md` |
| Install the agent-agnostic skill | `uvx docsense skill install` |

## Install

Run directly with `uvx` (no setup or model downloads needed):

```bash
uvx docsense scan .
```

Or install globally as a `uv` tool:

```bash
uv tool install docsense
docsense skill install
```

## What DocSense checks

DocSense scores four dimensions out of 100 and reports every raw metric alongside the score. See [docs/METRICS.md](docs/METRICS.md) for the full rule list and [docs/CONTRACTS.md](docs/CONTRACTS.md) for the AST contract checker.

| Dimension | Weight | Focus |
| --- | ---: | --- |
| **Readability** | 30 | Working-memory load: length-standardised dependency distance, sentence tail length, stacked noun compounds, reduced object relatives, denominal verbs, inanimate-agent verbs, and unusual n-grams. |
| **Efficiency** | 20 | Signal-to-noise: filler intros, hedge words, vague phrasing, name-restating docstrings, and duplicated blocks across files. |
| **Usefulness** | 30 | Code contracts and navigability: docstrings on complex public functions, route handlers, Pydantic schemas, env vars, headings, and examples. |
| **Maintainability** | 20 | Drift detection: stale parameter names in docstrings, broken local links or anchors, and outdated Python imports in Markdown examples. |

DocSense never rewards brevity at the expense of clarity. Complex code deserves a thorough explanation; trivial helpers are not flagged for missing docstrings.

## Pre-commit hook

Add DocSense to `.pre-commit-config.yaml`:

```yaml
repos:
  - repo: https://github.com/Spiruel/docsense
    rev: v0.1.0
    hooks:
      - id: docsense-check
```

## Agent-agnostic skill

DocSense bundles [SKILL.md](SKILL.md) inside the PyPI wheel. Install it for Antigravity, Claude Code, Codex, Cursor, or your current repo:

```bash
docsense skill install --target agents   # ~/.agents/skills/docsense/SKILL.md
docsense skill install --target all      # agents + claude + codex
docsense skill install --project         # ./.agents/skills/docsense/SKILL.md
docsense skill path                      # Print bundled SKILL.md path
```

## Optional extras

Core analysis runs in pure Python in milliseconds. Optional extras add `spaCy` Universal Dependencies parsing and LLM review:

```bash
uv pip install "docsense[nlp]"   # spaCy UD parsing + wordfreq Zipf scores
uv pip install "docsense[llm]"   # Optional --llm semantic review (OPENAI_API_KEY)
```

## Configuration

Run `docsense init` to create `.docsense.yml`, or add a `[tool.docsense]` section to `pyproject.toml`.

## Publish to PyPI

```bash
uv build
uv publish
```
