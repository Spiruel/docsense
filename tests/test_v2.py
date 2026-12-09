"""Tests for v2 contracts, counterfactual eval, fixer, badge/tab parsing, and skill CLI."""

import json
from pathlib import Path

from click.testing import CliRunner

from docsense.analyzer import scan_path
from docsense.cli import main
from docsense.config import DocSenseConfig
from docsense.linguistic import analyze_linguistics
from docsense.parser import ProseBlock, parse_markdown


def test_badge_links_and_tab_anchors_do_not_pollute_metrics(tmp_path: Path) -> None:
    md = tmp_path / "README.md"
    md.write_text(
        "# Demo\n\n"
        "Community: [![Slack](https://img.shields.io/badge/slack-blue)](https://slack.example.com/invite) "
        "[![Docs](https://img.shields.io/badge/docs-green)](https://docs.example.com/en/stable/)\n\n"
        "## Usage\n\n"
        "Switch tabs: [pip](#tab-panel-0-0) | [uv](#tab-panel-0-1).\n\n"
        "First we'll import various classes so remote sensing experts can explore machine learning solutions.\n",
        encoding="utf-8",
    )
    doc = parse_markdown(md)
    # Badge URLs must not leak into prose
    assert all(
        "shields.io" not in b.text and "slack.example.com" not in b.text for b in doc.prose_blocks
    )

    rep = scan_path(md)
    assert rep.contracts.broken_anchors == 0
    assert rep.linguistic.stacked_noun_compounds == 0


def test_v2_contracts_routes_pydantic_envvars_and_md_symbols(tmp_path: Path) -> None:
    pkg = tmp_path / "myapp"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "api.py").write_text(
        "import os\n"
        "from pydantic import BaseModel\n\n"
        "API_SECRET = os.environ['MYAPP_SECRET_TOKEN']\n\n"
        "class UserConfig(BaseModel):\n"
        "    host: str\n"
        "    port: int\n"
        "    retries: int\n"
        "    timeout: float\n\n"
        "@app.get('/health')\n"
        "def health_check():\n"
        "    return {'ok': True}\n",
        encoding="utf-8",
    )
    (tmp_path / "README.md").write_text(
        "# MyApp\n\n## Usage\n\n```python\nfrom myapp.api import NonExistentHelper\n```\n",
        encoding="utf-8",
    )

    rep = scan_path(tmp_path)
    rule_ids = {f.rule_id for f in rep.all_findings}
    assert "DS306" in rule_ids  # undocumented route handler
    assert "DS307" in rule_ids  # undocumented MYAPP_SECRET_TOKEN
    assert "DS308" in rule_ids  # undocumented 4-field Pydantic model
    assert "DS404" in rule_ids  # NonExistentHelper imported in README


def test_counterfactual_eval_and_safe_fix_and_variadic_check(tmp_path: Path) -> None:
    code = tmp_path / "loader.py"
    code.write_text(
        "import os\n"
        "def load_items(source_url: str, timeout: int = 10):\n"
        "    key = os.getenv('LOADER_API_KEY')\n"
        "    if not source_url:\n"
        "        raise ValueError('missing url')\n"
        "    return [key, source_url, timeout]\n",
        encoding="utf-8",
    )
    bad_doc = tmp_path / "bad.md"
    bad_doc.write_text(
        "# Loader\n\n"
        "Please note that this tool seamlessly utilizes `load_items` in order to fetch records.\n",
        encoding="utf-8",
    )
    good_doc = tmp_path / "good.md"
    good_doc.write_text(
        "# Loader\n\n## API\n\n"
        "`load_items(source_url, timeout)` fetches records using `LOADER_API_KEY`. "
        "It raises `ValueError` when `source_url` is empty.\n",
        encoding="utf-8",
    )

    runner = CliRunner()

    # Counterfactual eval compares original vs candidate
    res_eval = runner.invoke(
        main,
        ["eval", str(code), str(bad_doc), "--candidate", str(good_doc), "--format", "json"],
    )
    assert res_eval.exit_code == 0, res_eval.output
    ev = json.loads(res_eval.output)
    assert ev["candidate"]["answerability_pct"] > ev["original"]["answerability_pct"]

    # Safe fix dry-run then --write preserves inline code
    res_fix_dry = runner.invoke(main, ["fix", str(bad_doc)])
    assert res_fix_dry.exit_code == 0
    assert "utilizes" in bad_doc.read_text(encoding="utf-8")

    res_fix_write = runner.invoke(main, ["fix", str(bad_doc), "--write"])
    assert res_fix_write.exit_code == 0
    updated = bad_doc.read_text(encoding="utf-8")
    assert "`load_items`" in updated
    assert "utilizes" not in updated
    assert "in order to" not in updated

    # Pre-commit style variadic paths
    res_multi = runner.invoke(main, ["check", str(good_doc), str(bad_doc)])
    assert res_multi.exit_code == 0, res_multi.output

    # Skill path & --project install
    res_path = runner.invoke(main, ["skill", "path"])
    assert res_path.exit_code == 0
    assert "SKILL.md" in res_path.output

    with runner.isolated_filesystem(temp_dir=tmp_path):
        res_proj = runner.invoke(main, ["skill", "install", "--project"])
        assert res_proj.exit_code == 0, res_proj.output
        assert Path(".agents/skills/docsense/SKILL.md").is_file()


def test_lexicon_avoids_verb_false_positives_in_noun_stacks() -> None:
    blocks = [
        ProseBlock(text="Many remote sensing applications involve working with datasets.", line=1)
    ]
    ling, _ = analyze_linguistics(blocks, "t.md", DocSenseConfig())
    assert ling.stacked_noun_compounds == 0
