"""Transparent 100-point scoring across the 4 DocSense dimensions.

Weights default to:
  - Readability:     30 pts  (cognitive load, sentence structure, arXiv:2610.29162 signals)
  - Efficiency:      20 pts  (signal-to-noise, redundancy, filler, duplication)
  - Usefulness:      30 pts  (documentation contracts, examples, scannable structure)
  - Maintainability: 20 pts  (link/anchor integrity, signature-to-docstring alignment)

Design invariant: Never reward brevity for its own sake or penalize thorough
technical explanations of complex systems.
"""

from __future__ import annotations

from docsense.config import DocSenseConfig
from docsense.models import (
    ContractMetrics,
    DimensionScores,
    EfficiencyMetrics,
    LinguisticMetrics,
)


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def score_file(
    file_type: str,
    ling: LinguisticMetrics,
    eff: EfficiencyMetrics,
    con: ContractMetrics,
    config: DocSenseConfig,
    md_file_count: int = 1,
) -> DimensionScores:
    """Compute a transparent 4-dimension score for a single file or aggregate repo."""
    w_read = config.weights.get("readability", 30.0)
    w_eff = config.weights.get("efficiency", 20.0)
    w_use = config.weights.get("usefulness", 30.0)
    w_maint = config.weights.get("maintainability", 20.0)

    # --- 1. Readability (0..w_read): pure comprehension load (arXiv:2610.29162) ---
    read_penalty = 0.0
    if ling.word_count >= 20:
        # Smooth sentence length curve (clean technical docs average 12-14 words)
        if ling.avg_sentence_words > 14.0:
            read_penalty += min(7.0, (ling.avg_sentence_words - 14.0) * 0.85)
        # Tail latency for reading: p90 sentence length above 20 words
        if ling.p90_sentence_words > 20.0:
            read_penalty += min(6.5, (ling.p90_sentence_words - 20.0) * 0.45)
        # Severe single-sentence overload (>40 words)
        if ling.max_sentence_words > 40:
            read_penalty += min(3.5, (ling.max_sentence_words - 40) * 0.07)
        # Feature 1: Length-standardized dependency distance (working-memory strain)
        if ling.normalized_dependency_distance > 0.95:
            read_penalty += min(6.5, (ling.normalized_dependency_distance - 0.95) * 16.0)
        # Feature 2: Unusual n-gram combinations above natural technical baseline (0.15)
        if ling.unusual_ngram_ratio > 0.15:
            read_penalty += min(3.5, (ling.unusual_ngram_ratio - 0.15) * 10.0)
        # Features 3-6 normalized per 100 words so long clear docs are never penalized for length
        read_penalty += min(5.0, ling.per_100_words(ling.stacked_noun_compounds) * 2.2)
        read_penalty += min(4.5, ling.per_100_words(ling.inanimate_agent_verbs) * 3.0)
        read_penalty += min(3.0, ling.per_100_words(ling.reduced_relatives) * 2.2)
        read_penalty += min(3.0, ling.per_100_words(ling.denominal_verbs) * 2.0)
        read_penalty += min(3.0, ling.per_100_words(ling.parenthetical_overloads) * 2.5)
        read_penalty += min(4.0, ling.wall_of_text_paragraphs * 1.5)

    readability = _clamp(w_read * (1.0 - read_penalty / 30.0), 0.0, w_read)

    # --- 2. Information Efficiency (0..w_eff), normalized by repo/doc scale ---
    eff_penalty = 0.0
    word_scale = max(1.0, ling.word_count / 250.0)
    sym_scale = max(1.0, con.public_symbols / 12.0)
    para_scale = max(1.0, ling.paragraph_count / 25.0)
    eff_penalty += min(6.0, (eff.filler_intros / word_scale) * 2.5)
    eff_penalty += min(4.0, (eff.hedge_words / word_scale) * 1.0)
    eff_penalty += min(3.0, ling.per_100_words(ling.vague_abstract_phrases) * 1.2)
    eff_penalty += min(6.0, (eff.redundant_docstrings / sym_scale) * 2.5)
    eff_penalty += min(6.0, (eff.duplicate_blocks / para_scale) * 3.0)
    efficiency = _clamp(w_eff * (1.0 - eff_penalty / 20.0), 0.0, w_eff)

    # --- 3. Technical Usefulness / Contracts & Navigability (0..w_use) ---
    use_penalty = 0.0
    if file_type in ("python", "repo"):
        if con.complex_symbols > 0:
            coverage = con.documented_complex_symbols / con.complex_symbols
            use_penalty += (1.0 - coverage) * 14.0
        use_penalty += min(6.0, con.missing_param_docs * 2.0)
        use_penalty += min(4.0, con.missing_raises_docs * 1.0)
        use_penalty += min(3.0, con.missing_return_docs * 1.0)
    if file_type in ("markdown", "repo"):
        if ling.word_count >= 150 and not con.has_structured_headings:
            use_penalty += 6.0
        if ling.word_count >= 150 and not con.has_examples:
            use_penalty += 3.0
        # Penalize unsplit monolithic pages (high words per Markdown file), never total repo size
        avg_words_per_md = ling.word_count / max(1, md_file_count)
        if avg_words_per_md > 1200:
            use_penalty += min(6.0, (avg_words_per_md - 1200) / 500.0)
    usefulness = _clamp(w_use * (1.0 - use_penalty / 30.0), 0.0, w_use)

    # --- 4. Maintainability (0..w_maint) ---
    maint_penalty = 0.0
    maint_penalty += min(10.0, con.stale_param_docs * 4.0)
    maint_penalty += min(10.0, con.broken_links * 3.5)
    maint_penalty += min(6.0, con.broken_anchors * 2.0)
    maintainability = _clamp(w_maint * (1.0 - maint_penalty / 20.0), 0.0, w_maint)

    return DimensionScores(
        readability=round(readability, 1),
        efficiency=round(efficiency, 1),
        usefulness=round(usefulness, 1),
        maintainability=round(maintainability, 1),
    )
