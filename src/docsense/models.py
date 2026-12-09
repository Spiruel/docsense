"""Core data models for DocSense reports and findings."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Severity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class Dimension(str, Enum):
    READABILITY = "readability"
    EFFICIENCY = "efficiency"
    USEFULNESS = "usefulness"
    MAINTAINABILITY = "maintainability"


@dataclass(slots=True)
class Finding:
    """A single actionable documentation issue with evidence and rewrite guidance."""

    rule_id: str
    dimension: Dimension
    severity: Severity
    file_path: str
    line: int
    message: str
    excerpt: str = ""
    suggestion: str = ""
    why: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "dimension": self.dimension.value,
            "severity": self.severity.value,
            "file_path": self.file_path,
            "line": self.line,
            "message": self.message,
            "excerpt": self.excerpt,
            "suggestion": self.suggestion,
            "why": self.why,
        }


@dataclass(slots=True)
class LinguisticMetrics:
    """Paper-grounded psycholinguistic metrics (arXiv:2610.29162)."""

    word_count: int = 0
    sentence_count: int = 0
    paragraph_count: int = 0
    avg_sentence_words: float = 0.0
    p90_sentence_words: float = 0.0
    max_sentence_words: int = 0
    avg_dependency_span: float = 0.0
    normalized_dependency_distance: float = 1.0
    max_clause_depth: int = 0
    stacked_noun_compounds: int = 0
    reduced_relatives: int = 0
    denominal_verbs: int = 0
    inanimate_agent_verbs: int = 0
    vague_abstract_phrases: int = 0
    unusual_ngram_ratio: float = 0.0
    passive_voice_count: int = 0
    parenthetical_overloads: int = 0
    wall_of_text_paragraphs: int = 0
    flesch_reading_ease: float = 0.0
    nlp_backend: str = "heuristic"

    def per_100_words(self, count: int) -> float:
        if self.word_count <= 0:
            return 0.0
        return round((count / self.word_count) * 100.0, 2)

    def to_dict(self) -> dict[str, Any]:
        return {
            "word_count": self.word_count,
            "sentence_count": self.sentence_count,
            "paragraph_count": self.paragraph_count,
            "avg_sentence_words": round(self.avg_sentence_words, 2),
            "p90_sentence_words": round(self.p90_sentence_words, 2),
            "max_sentence_words": self.max_sentence_words,
            "avg_dependency_span": round(self.avg_dependency_span, 2),
            "normalized_dependency_distance": round(self.normalized_dependency_distance, 2),
            "max_clause_depth": self.max_clause_depth,
            "stacked_noun_compounds": self.stacked_noun_compounds,
            "stacked_noun_per_100w": self.per_100_words(self.stacked_noun_compounds),
            "reduced_relatives": self.reduced_relatives,
            "denominal_verbs": self.denominal_verbs,
            "denominal_per_100w": self.per_100_words(self.denominal_verbs),
            "inanimate_agent_verbs": self.inanimate_agent_verbs,
            "inanimate_agent_per_100w": self.per_100_words(self.inanimate_agent_verbs),
            "vague_abstract_phrases": self.vague_abstract_phrases,
            "vague_abstract_per_100w": self.per_100_words(self.vague_abstract_phrases),
            "unusual_ngram_ratio": round(self.unusual_ngram_ratio, 4),
            "passive_voice_count": self.passive_voice_count,
            "parenthetical_overloads": self.parenthetical_overloads,
            "wall_of_text_paragraphs": self.wall_of_text_paragraphs,
            "flesch_reading_ease": round(self.flesch_reading_ease, 1),
            "nlp_backend": self.nlp_backend,
        }


@dataclass(slots=True)
class EfficiencyMetrics:
    """Information efficiency and signal-to-noise metrics."""

    filler_intros: int = 0
    redundant_docstrings: int = 0
    duplicate_blocks: int = 0
    hedge_words: int = 0
    prose_to_code_ratio: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "filler_intros": self.filler_intros,
            "redundant_docstrings": self.redundant_docstrings,
            "duplicate_blocks": self.duplicate_blocks,
            "hedge_words": self.hedge_words,
            "prose_to_code_ratio": round(self.prose_to_code_ratio, 2),
        }


@dataclass(slots=True)
class ContractMetrics:
    """Documentation type-checker & maintainability metrics."""

    public_symbols: int = 0
    complex_symbols: int = 0
    documented_complex_symbols: int = 0
    missing_param_docs: int = 0
    stale_param_docs: int = 0
    missing_raises_docs: int = 0
    missing_return_docs: int = 0
    links_checked: int = 0
    broken_links: int = 0
    broken_anchors: int = 0
    has_examples: bool = False
    has_structured_headings: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "public_symbols": self.public_symbols,
            "complex_symbols": self.complex_symbols,
            "documented_complex_symbols": self.documented_complex_symbols,
            "missing_param_docs": self.missing_param_docs,
            "stale_param_docs": self.stale_param_docs,
            "missing_raises_docs": self.missing_raises_docs,
            "missing_return_docs": self.missing_return_docs,
            "links_checked": self.links_checked,
            "broken_links": self.broken_links,
            "broken_anchors": self.broken_anchors,
            "has_examples": self.has_examples,
            "has_structured_headings": self.has_structured_headings,
        }


@dataclass(slots=True)
class DimensionScores:
    """Transparent 100-point breakdown across the 4 DocSense dimensions."""

    readability: float = 30.0
    efficiency: float = 20.0
    usefulness: float = 30.0
    maintainability: float = 20.0

    @property
    def total(self) -> float:
        return round(self.readability + self.efficiency + self.usefulness + self.maintainability, 1)

    @property
    def grade(self) -> str:
        t = self.total
        if t >= 88:
            return "Excellent"
        if t >= 75:
            return "Good"
        if t >= 60:
            return "Needs improvement"
        return "Poor"

    def to_dict(self) -> dict[str, Any]:
        return {
            "total": self.total,
            "grade": self.grade,
            "readability": round(self.readability, 1),
            "efficiency": round(self.efficiency, 1),
            "usefulness": round(self.usefulness, 1),
            "maintainability": round(self.maintainability, 1),
        }


@dataclass(slots=True)
class FileReport:
    """Complete analysis result for a single Markdown or Python file."""

    file_path: str
    file_type: str  # "markdown" | "python"
    scores: DimensionScores
    linguistic: LinguisticMetrics
    efficiency: EfficiencyMetrics
    contracts: ContractMetrics
    findings: list[Finding] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "file_path": self.file_path,
            "file_type": self.file_type,
            "scores": self.scores.to_dict(),
            "linguistic": self.linguistic.to_dict(),
            "efficiency": self.efficiency.to_dict(),
            "contracts": self.contracts.to_dict(),
            "findings": [f.to_dict() for f in self.findings],
        }


@dataclass(slots=True)
class RepoReport:
    """Aggregated analysis result for a repository or directory."""

    root_path: str
    files_scanned: int
    markdown_files: int
    python_files: int
    elapsed_ms: float
    scores: DimensionScores
    linguistic: LinguisticMetrics
    efficiency: EfficiencyMetrics
    contracts: ContractMetrics
    file_reports: list[FileReport] = field(default_factory=list)
    cross_file_findings: list[Finding] = field(default_factory=list)

    @property
    def all_findings(self) -> list[Finding]:
        items: list[Finding] = list(self.cross_file_findings)
        for fr in self.file_reports:
            items.extend(fr.findings)
        return items

    def top_findings(self, n: int = 5) -> list[Finding]:
        severity_rank = {Severity.ERROR: 0, Severity.WARNING: 1, Severity.INFO: 2}
        return sorted(
            self.all_findings,
            key=lambda f: (severity_rank[f.severity], f.dimension.value, f.file_path, f.line),
        )[:n]

    def to_dict(self) -> dict[str, Any]:
        return {
            "root_path": self.root_path,
            "files_scanned": self.files_scanned,
            "markdown_files": self.markdown_files,
            "python_files": self.python_files,
            "elapsed_ms": round(self.elapsed_ms, 1),
            "scores": self.scores.to_dict(),
            "linguistic": self.linguistic.to_dict(),
            "efficiency": self.efficiency.to_dict(),
            "contracts": self.contracts.to_dict(),
            "cross_file_findings": [f.to_dict() for f in self.cross_file_findings],
            "files": [fr.to_dict() for fr in self.file_reports],
        }
