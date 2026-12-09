# Documentation Contracts, Eval, and Fix

DocSense treats documentation as a contract implied by your code. Instead of checking whether every helper has a comment, it focuses on non-trivial public interfaces and drift.

## Python AST contract checks

When you scan a Python repo, DocSense parses each file's AST and checks:

- **Complex public functions (`DS301`):** Flags public functions without a docstring only when they have `complexity >= 4`, 3+ parameters, or explicit `raise` statements. Trivial helpers and `test_*` functions are skipped.
- **Signature drift (`DS401`, `DS302`):** Flags docstrings that mention renamed or removed parameters, or omit parameters from an `Args:` block.
- **Failure modes and returns (`DS303`, `DS304`):** Flags complex functions that raise exceptions or return untyped values without documenting them.
- **API & schema contracts (`DS306`–`DS308`):** Flags undocumented FastAPI/Flask route handlers, 4+ field Pydantic models without descriptions, and `os.environ` / `os.getenv` keys missing from Markdown or `.env.example`.
- **Markdown example drift (`DS404`):** Checks `from <local_pkg> import <Symbol>` inside fenced Python blocks against the repo's real AST.

## Counterfactual comprehension eval

Use `docsense eval` to test whether a doc answers concrete questions derived from a Python module's AST:

```bash
docsense eval src/app.py README.md
docsense eval src/app.py README.md --candidate README.rewritten.md
```

It reports contract answerability (`%` of code-derived questions answered), readability score, and words per answered fact. Pass `--llm` with `OPENAI_API_KEY` set to run a blind LLM reader quiz on both versions.

## Safe plain-English fixes

Use `docsense fix` to preview unambiguous, code-preserving rewrites with a unified diff and before/after score:

```bash
docsense fix README.md           # Dry run (shows diff and score delta)
docsense fix README.md --write   # Apply safe rewrites in place
```

Fenced code blocks and inline `` `code` `` spans are never modified.
