# Real-World Documentation Benchmarks

**Timestamp:** 2026-12-09 (`docsense 0.1.1`, pure-Python heuristic backend, `--docs-only`)

We benchmarked open-source repos frequently praised or criticised in Reddit threads (`r/Python`, `r/LocalLLaMA`, `r/MachineLearning`, `r/ClaudeAI`). The goal is to verify that DocSense separates clear docs from hard-to-read docs.

## Benchmark comparison

| Repository | Community reputation | Files / words | Total (/100) | Read (/30) | Eff (/20) | Avg / p90 words | Norm. MDD | Stacked nouns /100w | Unusual n-grams | Flesch |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **TorchGeo** (`microsoft/torchgeo`) | Praised | 12 / 5,170 | **96.7** | 26.8 | 19.9 | 13.0 / 21 | 0.93 | 0.37 | 22.9% | 47.6 |
| **FastAPI** (`fastapi/fastapi`) | Praised | 7 / 7,605 | **93.7*** | 24.4 | 19.3 | 11.5 / 20 | 0.95 | 0.26 | 15.3% | 59.5 |
| **Rich** (`Textualize/rich`) | Praised | 7 / 6,851 | **93.7** | 23.7 | 20.0 | 13.6 / 24 | 1.03 | 0.18 | 24.0% | 55.6 |
| **LangChain** (`langchain-ai/langchain`) | Criticised | 5 / 1,312 | **91.5** | 27.6 | 13.9 | 12.8 / 20 | 0.91 | 0.08 | 37.2% | 40.4 |
| **Boto3** (`boto/boto3`) | Criticised | 6 / 5,430 | **89.6** | 25.9 | 19.7 | 12.4 / 21 | 0.97 | 0.57 | 21.5% | 32.4 |
| **Pydantic AI Coder** (`pydantic.dev`) | Reference page | 1 / 4,462 | **82.6** | 18.6 | 20.0 | 16.3 / 30 | 0.97 | 0.04 | 18.9% | 60.0 |
| **Anthropic Python SDK** (`anthropics/anthropic-sdk-python`) | Criticised | 3 / 3,605 | **79.9** | 19.9 | 20.0 | 8.4 / 11 | 1.07 | 6.69 | 46.6% | 8.4 |

*\*FastAPI is scored with intact repo links. Downloading pages into one folder breaks relative `../tutorial/` links and drops Maintainability from 20 to 8.*

## Key observations

- **Praised vs. criticised Python repos:** Praised guides (`TorchGeo`, `FastAPI`, `Rich`) average **94.7 / 100** with **20.7%** unusual n-grams and **54.2** Flesch Reading Ease. Criticised repo docs (`LangChain`, `Boto3`, `Anthropic Python SDK`) average **87.0 / 100** with **35.1%** unusual n-grams and **27.1** Flesch Reading Ease.
- **What DocSense caught:** In `anthropic-sdk-python`, it flags dense auto-generated reference prose (`6.69` stacked nouns per 100 words, `46.6%` unusual n-grams). In `langchain`, it flags duplicated boilerplate and vague wording (Efficiency `13.9/20`). In `pydantic-ai-coder`, it flags a `4,462`-word single page with long tail sentences (`p90 = 30` words).
- **Limits of static prose checks:** Curated web guides such as `docs.anthropic.com` score **96.7 / 100** on prose clarity alone. Catching API drift requires DocSense's AST contract checks (`DS401`, `DS404`) and `docsense eval` against the live codebase.

## Reproduce

Run `docsense compare` against any two local repositories or documentation directories:

```bash
uvx docsense compare ./repo-a ./repo-b --docs-only
```
