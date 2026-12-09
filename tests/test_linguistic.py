"""Tests for psycholinguistic metrics grounded in arXiv:2610.29162."""

from docsense.config import DocSenseConfig
from docsense.linguistic import analyze_linguistics
from docsense.models import ContractMetrics, EfficiencyMetrics
from docsense.parser import ProseBlock
from docsense.scoring import score_file


def test_detects_vague_abstract_and_inanimate_agent() -> None:
    text = (
        "The processing pipeline facilitates the transformation of incoming data "
        "representations into their corresponding normalized output structures. "
        "This module seamlessly leverages a comprehensive architecture to orchestrate "
        "downstream tasks in order to ensure robust execution."
    )
    blocks = [ProseBlock(text=text, line=1)]
    cfg = DocSenseConfig()
    ling, findings = analyze_linguistics(blocks, "bad.md", cfg)

    rule_ids = {f.rule_id for f in findings}
    assert ling.inanimate_agent_verbs >= 1
    assert ling.vague_abstract_phrases >= 4
    assert "DS105" in rule_ids
    assert "DS106" in rule_ids
    # DS106 is an Efficiency clarity hint, not a Readability/AI-detector error
    ds106 = [f for f in findings if f.rule_id == "DS106"]
    assert all(f.dimension.value == "efficiency" and f.severity.value == "info" for f in ds106)


def test_length_standardized_dependency_separates_center_embedding_from_right_branching() -> None:
    cfg = DocSenseConfig()
    right_branching = [
        ProseBlock(
            text="Run the script from the repo root to open the local browser and sign in with your team account.",
            line=1,
        )
    ]
    center_embedded = [
        ProseBlock(
            text=(
                "The config, which the migration runner (when run locally under staging flags) "
                "generates, expects a valid token before it decides to retry."
            ),
            line=1,
        )
    ]
    rb_ling, _ = analyze_linguistics(right_branching, "rb.md", cfg)
    ce_ling, _ = analyze_linguistics(center_embedded, "ce.md", cfg)
    inan_ling, _ = analyze_linguistics(
        [ProseBlock(text="The config expects a valid token and the harness refuses to start.", line=1)],
        "inan.md",
        cfg,
    )

    assert ce_ling.normalized_dependency_distance > rb_ling.normalized_dependency_distance + 0.2
    assert inan_ling.inanimate_agent_verbs >= 2


def test_denominal_verbs_ignore_noun_uses() -> None:
    cfg = DocSenseConfig()
    verb_use = [
        ProseBlock(text="We will sunset the legacy API and it surfaces schema drift.", line=1)
    ]
    noun_use = [
        ProseBlock(text="Minimize the attack surface and review each GitHub action.", line=1)
    ]

    v_ling, v_findings = analyze_linguistics(verb_use, "v.md", cfg)
    n_ling, _ = analyze_linguistics(noun_use, "n.md", cfg)

    assert v_ling.denominal_verbs >= 2
    assert any(f.rule_id == "DS109" for f in v_findings)
    assert n_ling.denominal_verbs == 0


def test_detects_stacked_noun_compounds() -> None:
    text = (
        "Configure the data representation transformation pipeline configuration "
        "before running the service."
    )
    blocks = [ProseBlock(text=text, line=1)]
    cfg = DocSenseConfig()
    ling, findings = analyze_linguistics(blocks, "nouns.md", cfg)

    assert ling.stacked_noun_compounds >= 1
    assert any(f.rule_id == "DS103" for f in findings)


def test_clean_human_prose_scores_much_higher_than_dense_ai_prose() -> None:
    cfg = DocSenseConfig()
    clean_blocks = [
        ProseBlock(
            text=(
                "CasePilot helps police officers review a case. It summarises the case files, "
                "answers questions with citations, and drafts the MG5 report. "
                "Run the script from the repo root to open the local UI."
            ),
            line=1,
        )
    ]
    dense_blocks = [
        ProseBlock(
            text=(
                "The processing pipeline facilitates the transformation of incoming data "
                "representation configuration artifacts into their corresponding normalized "
                "output structures (which downstream consumers subsequently validate across "
                "multiple schema boundaries) while seamlessly leveraging a comprehensive "
                "architecture (as configured in the environment manifest) in order to "
                "orchestrate robust multi-stage execution workflows."
            ),
            line=1,
        )
    ]

    clean_ling, _ = analyze_linguistics(clean_blocks, "clean.md", cfg)
    dense_ling, _ = analyze_linguistics(dense_blocks, "dense.md", cfg)

    clean_score = score_file(
        "markdown",
        clean_ling,
        EfficiencyMetrics(),
        ContractMetrics(has_examples=True, has_structured_headings=True),
        cfg,
    )
    dense_score = score_file(
        "markdown",
        dense_ling,
        EfficiencyMetrics(),
        ContractMetrics(has_examples=True, has_structured_headings=True),
        cfg,
    )

    assert clean_score.readability > dense_score.readability + 10.0
    assert clean_score.total > 90.0
    assert dense_score.total < 78.0
