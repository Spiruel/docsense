"""CLI integration tests for DocSense."""

import json
from pathlib import Path

from click.testing import CliRunner

from docsense.cli import main


def test_cli_scan_compare_and_skill(tmp_path: Path) -> None:
    repo_a = tmp_path / "repo_a"
    repo_b = tmp_path / "repo_b"
    repo_a.mkdir()
    repo_b.mkdir()

    (repo_a / "README.md").write_text(
        "# Tool A\n\n## Usage\n\nRun `tool-a` to check files. It exits 0 when all checks pass.\n\n```sh\ntool-a .\n```\n",
        encoding="utf-8",
    )
    (repo_b / "README.md").write_text(
        "# Tool B\n\n"
        "In this document, we will discuss how the processing pipeline facilitates the "
        "transformation of incoming data representation configuration structures while "
        "seamlessly leveraging a comprehensive robust architecture in order to orchestrate "
        "downstream execution workflows.\n\n"
        "See [missing](DEAD.md).\n",
        encoding="utf-8",
    )

    runner = CliRunner()

    # scan json
    res_scan = runner.invoke(main, ["scan", str(repo_a), "--format", "json"])
    assert res_scan.exit_code == 0, res_scan.output
    data = json.loads(res_scan.output)
    assert data["scores"]["total"] > 90.0

    # scan sarif
    res_sarif = runner.invoke(main, ["scan", str(repo_b), "--format", "sarif"])
    assert res_sarif.exit_code == 0
    sarif = json.loads(res_sarif.output)
    assert sarif["version"] == "2.1.0"
    assert len(sarif["runs"][0]["results"]) >= 3

    # compare json
    res_cmp = runner.invoke(
        main, ["compare", str(repo_a), str(repo_b), "--docs-only", "--format", "json"]
    )
    assert res_cmp.exit_code == 0
    cmp_data = json.loads(res_cmp.output)
    assert cmp_data["delta_total"] > 15.0

    # check fails on repo_b with --strict-links
    res_chk = runner.invoke(main, ["check", str(repo_b), "--strict-links"])
    assert res_chk.exit_code == 1

    # skill show & install
    res_show = runner.invoke(main, ["skill", "show"])
    assert res_show.exit_code == 0
    assert "name: docsense" in res_show.output

    dest = tmp_path / "installed_skill"
    res_inst = runner.invoke(main, ["skill", "install", "--dest", str(dest)])
    assert res_inst.exit_code == 0
    assert (dest / "SKILL.md").is_file()
