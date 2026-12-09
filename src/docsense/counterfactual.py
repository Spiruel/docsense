"""Layer 3 counterfactual comprehension evaluator (docsense eval).

Tests whether documentation actually enables a reader to answer concrete
questions derived from the source code's AST (inputs, outputs, side effects,
assumptions, raised exceptions, env vars) — comparing original vs rewritten docs
without rewarding brevity at the expense of comprehension.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from docsense.config import DocSenseConfig
from docsense.linguistic import analyze_linguistics
from docsense.models import ContractMetrics, EfficiencyMetrics
from docsense.parser import parse_markdown, parse_python
from docsense.scoring import score_file


@dataclass(slots=True)
class ComprehensionQuestion:
    category: str  # api | params | returns | raises | side_effects | env_var
    question: str
    expected_terms: list[str]
    symbol: str = ""


@dataclass(slots=True)
class EvalResult:
    doc_path: str
    word_count: int
    readability_score: float
    questions_total: int
    questions_answered: int
    unanswered: list[ComprehensionQuestion] = field(default_factory=list)
    llm_accuracy: float | None = None

    @property
    def answerability_pct(self) -> float:
        if self.questions_total == 0:
            return 100.0
        return round((self.questions_answered / self.questions_total) * 100.0, 1)

    @property
    def words_per_fact(self) -> float:
        if self.questions_answered == 0:
            return float(self.word_count)
        return round(self.word_count / self.questions_answered, 1)

    def to_dict(self) -> dict[str, Any]:
        return {
            "doc_path": self.doc_path,
            "word_count": self.word_count,
            "readability_score": self.readability_score,
            "questions_total": self.questions_total,
            "questions_answered": self.questions_answered,
            "answerability_pct": self.answerability_pct,
            "words_per_fact": self.words_per_fact,
            "llm_accuracy": self.llm_accuracy,
            "unanswered": [q.question for q in self.unanswered],
        }


def generate_questions_from_code(code_path: Path) -> list[ComprehensionQuestion]:
    """Derive objective comprehension questions from a Python module's AST."""
    py_doc = parse_python(code_path)
    questions: list[ComprehensionQuestion] = []

    for sym in py_doc.symbols:
        if sym.kind == "module" or not sym.is_public:
            continue
        if sym.kind in ("function", "class"):
            questions.append(
                ComprehensionQuestion(
                    category="api",
                    question=f"What does `{sym.qualname}` do?",
                    expected_terms=[sym.name.lower()],
                    symbol=sym.qualname,
                )
            )
        if sym.params and (sym.complexity >= 3 or len(sym.params) >= 2):
            questions.append(
                ComprehensionQuestion(
                    category="params",
                    question=f"What inputs does `{sym.qualname}` accept ({', '.join(sym.params[:4])})?",
                    expected_terms=[p.lower() for p in sym.params[:4]],
                    symbol=sym.qualname,
                )
            )
        if sym.raises:
            questions.append(
                ComprehensionQuestion(
                    category="raises",
                    question=f"When does `{sym.qualname}` fail or raise {', '.join(sym.raises)}?",
                    expected_terms=[e.lower() for e in sym.raises]
                    + ["error", "fail", "raise", "exception"],
                    symbol=sym.qualname,
                )
            )
        if sym.has_side_effects and sym.kind == "function":
            questions.append(
                ComprehensionQuestion(
                    category="side_effects",
                    question=f"What side effects (I/O, files, network) does `{sym.qualname}` perform?",
                    expected_terms=[sym.name.lower()],
                    symbol=sym.qualname,
                )
            )

    for env_name, _ in py_doc.env_vars[:6]:
        questions.append(
            ComprehensionQuestion(
                category="env_var",
                question=f"What is the `{env_name}` environment variable used for?",
                expected_terms=[env_name.lower()],
                symbol=env_name,
            )
        )

    return questions


def _answerable_offline(doc_text_lower: str, q: ComprehensionQuestion) -> bool:
    if q.category == "params":
        # Answered if at least half of the parameters are mentioned
        hits = sum(1 for t in q.expected_terms if re.search(rf"\b{re.escape(t)}\b", doc_text_lower))
        return hits >= max(1, (len(q.expected_terms) + 1) // 2)
    return any(re.search(rf"\b{re.escape(t)}\b", doc_text_lower) for t in q.expected_terms)


def _llm_comprehension_score(
    doc_text: str,
    questions: list[ComprehensionQuestion],
    model: str | None = None,
) -> float | None:
    """Optionally run a blind LLM reader on the doc to score comprehension accuracy."""
    key = os.environ.get("DOCSENSE_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if not key or not questions:
        return None
    base = (
        os.environ.get("DOCSENSE_LLM_BASE_URL")
        or os.environ.get("OPENAI_BASE_URL")
        or "https://api.openai.com/v1"
    ).rstrip("/")
    chosen_model = model or os.environ.get("DOCSENSE_LLM_MODEL") or "gpt-4o-mini"

    q_list = "\n".join(f"{i + 1}. {q.question}" for i, q in enumerate(questions[:10]))
    payload = {
        "model": chosen_model,
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "system",
                "content": (
                    "Answer each question using ONLY the provided documentation. "
                    'Return JSON: {"answered": [true/false, ...]} where true means '
                    "the documentation gives a clear, concrete answer without guessing."
                ),
            },
            {
                "role": "user",
                "content": f"Documentation:\n{doc_text[:10000]}\n\nQuestions:\n{q_list}",
            },
        ],
    }
    req = urllib.request.Request(
        f"{base}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        parsed = json.loads(data["choices"][0]["message"]["content"])
        answers = parsed.get("answered", [])
        if answers:
            return round((sum(1 for a in answers if a) / len(answers)) * 100.0, 1)
    except (urllib.error.URLError, KeyError, ValueError):
        return None
    return None


def evaluate_doc_against_code(
    code_path: Path,
    doc_path: Path,
    use_llm: bool = False,
    model: str | None = None,
) -> EvalResult:
    """Evaluate how well a doc answers code-derived comprehension questions."""
    questions = generate_questions_from_code(code_path)
    md_doc = parse_markdown(doc_path)
    cfg = DocSenseConfig()
    ling, _ = analyze_linguistics(md_doc.prose_blocks, str(doc_path), cfg)
    scores = score_file(
        "markdown",
        ling,
        EfficiencyMetrics(),
        ContractMetrics(
            has_examples=md_doc.code_block_count > 0,
            has_structured_headings=len(md_doc.headings) >= 2,
        ),
        cfg,
    )

    raw_lower = md_doc.raw_text.lower()
    answered = 0
    unanswered: list[ComprehensionQuestion] = []
    for q in questions:
        if _answerable_offline(raw_lower, q):
            answered += 1
        else:
            unanswered.append(q)

    llm_acc = _llm_comprehension_score(md_doc.raw_text, questions, model=model) if use_llm else None

    return EvalResult(
        doc_path=str(doc_path),
        word_count=ling.word_count,
        readability_score=scores.readability,
        questions_total=len(questions),
        questions_answered=answered,
        unanswered=unanswered,
        llm_accuracy=llm_acc,
    )
