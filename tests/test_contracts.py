"""Tests for Python AST documentation type checker & Markdown link checks."""

from pathlib import Path

from docsense.config import DocSenseConfig
from docsense.contracts import (
    analyze_markdown_contracts,
    analyze_python_contracts,
    build_headings_index,
)
from docsense.efficiency import analyze_efficiency
from docsense.parser import parse_markdown, parse_python


def test_python_contract_checker_flags_stale_params_and_ignores_trivial_helpers(
    tmp_path: Path,
) -> None:
    src = '''
def add(a: int, b: int) -> int:
    return a + b

def get_user():
    """Get the user."""
    return {}

def download_dataset(url: str, destination: Path, retries: int = 3) -> Path:
    """Download a dataset.

    Args:
        url: Remote URL.
        target_dir: Old renamed parameter.
    """
    if not url:
        raise ValueError("empty url")
    for _ in range(retries):
        if destination.exists():
            return destination
    raise RuntimeError("failed")
'''
    p = tmp_path / "sample.py"
    p.write_text(src, encoding="utf-8")
    py_doc = parse_python(p)
    cfg = DocSenseConfig()

    con, findings = analyze_python_contracts(py_doc, cfg)
    eff, eff_findings = analyze_efficiency(
        py_doc.prose_blocks, str(p), py_doc.prose_lines, py_doc.code_lines, py_doc.symbols
    )

    rule_ids = {f.rule_id for f in findings}
    # `add` is trivial -> not flagged for missing docstring
    assert not any("`add`" in f.message for f in findings)
    # `get_user` docstring merely restates its name
    assert eff.redundant_docstrings == 1
    assert any(f.rule_id == "DS203" for f in eff_findings)
    # `download_dataset` has stale param `target_dir`, missing `destination` & `retries`, missing raises
    assert con.stale_param_docs == 1
    assert con.missing_param_docs == 2
    assert con.missing_raises_docs == 1
    assert {"DS401", "DS302", "DS303"}.issubset(rule_ids)


def test_markdown_link_and_anchor_validation(tmp_path: Path) -> None:
    (tmp_path / "GUIDE.md").write_text(
        "# Setup Guide\n\n## Installing\n\nRun `uv sync`.\n", encoding="utf-8"
    )
    readme = tmp_path / "README.md"
    readme.write_text(
        "# Project\n\n"
        "See [Install](GUIDE.md#installing), [Bad Anchor](GUIDE.md#missing-section), "
        "and [Dead File](NOPE.md).\n",
        encoding="utf-8",
    )

    docs = [parse_markdown(tmp_path / "GUIDE.md"), parse_markdown(readme)]
    idx = build_headings_index(docs)
    con, findings = analyze_markdown_contracts(docs[1], tmp_path, idx)

    assert con.links_checked == 3
    assert con.broken_links == 1
    assert con.broken_anchors == 1
    rule_ids = {f.rule_id for f in findings}
    assert "DS402" in rule_ids
    assert "DS403" in rule_ids
