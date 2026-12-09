"""DocSense CLI — uv/ruff-style documentation quality gate."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click
from rich import box
from rich.console import Console
from rich.table import Table

from docsense import __version__
from docsense.analyzer import compare_paths, get_git_changed_files, scan_path
from docsense.config import load_config, load_default_yaml_text
from docsense.counterfactual import evaluate_doc_against_code
from docsense.fixer import fix_file
from docsense.reporters import (
    render_markdown_repo,
    render_rich_comparison,
    render_rich_repo,
    render_sarif,
)
from docsense.semantic import review_file_with_llm
from docsense.skill_installer import (
    AGENT_TARGETS,
    install_skill,
    load_skill_text,
    maybe_skill_install_hint,
    resolve_skill_source_path,
)

console = Console()


def _resolve_extensions(docs_only: bool, code_only: bool) -> set[str] | None:
    if docs_only and code_only:
        raise click.UsageError("Cannot combine --docs-only and --code-only.")
    if docs_only:
        return {".md"}
    if code_only:
        return {".py"}
    return None


def _run_scan(
    paths: tuple[Path, ...],
    docs_only: bool,
    code_only: bool,
    diff_ref: str | None,
    config_path: Path | None = None,
):
    exts = _resolve_extensions(docs_only, code_only)
    if not paths:
        paths = (Path("."),)

    if diff_ref:
        repo_root = paths[0] if paths[0].is_dir() else paths[0].parent
        try:
            changed = get_git_changed_files(repo_root.resolve(), diff_ref)
        except RuntimeError as exc:
            raise click.ClickException(str(exc)) from exc
        cfg = load_config(repo_root, config_path=config_path)
        return scan_path(repo_root, config=cfg, only_extensions=exts, explicit_files=changed)

    if len(paths) == 1:
        cfg = load_config(paths[0], config_path=config_path)
        return scan_path(paths[0], config=cfg, only_extensions=exts)

    # Multiple explicit file paths (e.g. passed by pre-commit)
    root = Path.cwd()
    cfg = load_config(root, config_path=config_path)
    return scan_path(root, config=cfg, only_extensions=exts, explicit_files=list(paths))


def _maybe_print_hint() -> None:
    hint = maybe_skill_install_hint()
    if hint:
        console.print(f"\n[dim]{hint}[/]")


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(__version__, prog_name="docsense")
def main() -> None:
    """DocSense: Documentation quality gate and cognitive-load linter.

    Measures readability (arXiv:2610.29162), information efficiency,
    documentation contracts, and maintainability across Markdown & Python repos.
    """


@main.command()
@click.argument("paths", nargs=-1, type=click.Path(exists=True, path_type=Path))
@click.option("--docs-only", is_flag=True, help="Scan Markdown files only.")
@click.option("--code-only", is_flag=True, help="Scan Python docstrings & contracts only.")
@click.option(
    "--diff",
    "diff_ref",
    type=str,
    default=None,
    help="Only scan files changed relative to a git ref (e.g. origin/main).",
)
@click.option(
    "--top",
    "top_n",
    type=int,
    default=8,
    show_default=True,
    help="Number of top findings to display.",
)
@click.option(
    "--format",
    "fmt",
    type=click.Choice(["rich", "json", "md", "sarif"], case_sensitive=False),
    default="rich",
    show_default=True,
    help="Output format.",
)
@click.option(
    "--fail-under", type=float, default=None, help="Exit 1 if total score is below this threshold."
)
@click.option(
    "--config",
    "config_path",
    type=click.Path(exists=True, path_type=Path),
    default=None,
    help="Path to custom .docsense.yml.",
)
def scan(
    paths: tuple[Path, ...],
    docs_only: bool,
    code_only: bool,
    diff_ref: str | None,
    top_n: int,
    fmt: str,
    fail_under: float | None,
    config_path: Path | None,
) -> None:
    """Scan one or more files/directories and report documentation quality metrics."""
    report = _run_scan(paths, docs_only, code_only, diff_ref, config_path=config_path)

    if fmt == "json":
        click.echo(json.dumps(report.to_dict(), indent=2))
    elif fmt == "md":
        click.echo(render_markdown_repo(report, top_n=top_n))
    elif fmt == "sarif":
        click.echo(render_sarif(report))
    else:
        render_rich_repo(report, console=console, top_n=top_n)
        _maybe_print_hint()

    if fail_under is not None and report.scores.total < fail_under:
        sys.exit(1)


@main.command()
@click.argument("paths", nargs=-1, type=click.Path(exists=True, path_type=Path))
@click.option("--docs-only", is_flag=True, help="Check Markdown files only.")
@click.option("--code-only", is_flag=True, help="Check Python files only.")
@click.option(
    "--diff",
    "diff_ref",
    type=str,
    default=None,
    help="Only check files changed relative to a git ref (e.g. origin/main).",
)
@click.option(
    "--fail-under", type=float, default=None, help="Override minimum passing score from config."
)
@click.option(
    "--strict-links",
    is_flag=True,
    help="Fail if any broken local link or stale docstring parameter exists.",
)
def check(
    paths: tuple[Path, ...],
    docs_only: bool,
    code_only: bool,
    diff_ref: str | None,
    fail_under: float | None,
    strict_links: bool,
) -> None:
    """Run DocSense as a CI, pre-commit, or coding-agent quality gate (exits 1 on failure)."""
    base = paths[0] if paths else Path(".")
    cfg = load_config(base)
    threshold = fail_under if fail_under is not None else cfg.fail_under
    report = _run_scan(paths, docs_only, code_only, diff_ref)

    if report.files_scanned == 0:
        console.print("[dim]No matching Markdown or Python files to check.[/]")
        return

    render_rich_repo(report, console=console, top_n=10)

    failed = False
    if report.scores.total < threshold:
        console.print(
            f"\n[bold red]FAIL[/] Score {report.scores.total:.1f} is below threshold {threshold:.1f}."
        )
        failed = True
    if strict_links and (
        report.contracts.broken_links > 0 or report.contracts.stale_param_docs > 0
    ):
        console.print(
            f"[bold red]FAIL[/] Found {report.contracts.broken_links} broken link(s) "
            f"and {report.contracts.stale_param_docs} stale parameter doc(s)."
        )
        failed = True

    _maybe_print_hint()

    if failed:
        sys.exit(1)
    console.print(f"\n[bold green]PASS[/] Score {report.scores.total:.1f} >= {threshold:.1f}.")


@main.command()
@click.argument("path_a", type=click.Path(exists=True, path_type=Path))
@click.argument("path_b", type=click.Path(exists=True, path_type=Path))
@click.option("--docs-only", is_flag=True, help="Compare Markdown documentation only.")
@click.option("--code-only", is_flag=True, help="Compare Python docstrings & contracts only.")
@click.option(
    "--format",
    "fmt",
    type=click.Choice(["rich", "json"], case_sensitive=False),
    default="rich",
    show_default=True,
)
def compare(path_a: Path, path_b: Path, docs_only: bool, code_only: bool, fmt: str) -> None:
    """Benchmark two repositories or files head-to-head."""
    exts = _resolve_extensions(docs_only, code_only)
    comp = compare_paths(path_a, path_b, only_extensions=exts)
    if fmt == "json":
        click.echo(json.dumps(comp.to_dict(), indent=2))
    else:
        render_rich_comparison(comp, console=console)


@main.command()
@click.argument("path", type=click.Path(exists=True, path_type=Path), default=Path("."))
@click.option(
    "--top", "top_n", type=int, default=15, show_default=True, help="Max findings to review."
)
@click.option(
    "--llm",
    is_flag=True,
    help="Run optional LLM semantic review on a single file (requires OPENAI_API_KEY).",
)
@click.option("--model", type=str, default=None, help="LLM model name when using --llm.")
def review(path: Path, top_n: int, llm: bool, model: str | None) -> None:
    """Inspect detailed findings, explanations, and concrete rewrite suggestions."""
    report = scan_path(path)
    render_rich_repo(report, console=console, top_n=top_n, show_files=False)

    if llm:
        if not path.is_file():
            raise click.UsageError("--llm currently requires a single file path.")
        console.print("\n[bold blue]Running LLM semantic review...[/]")
        try:
            res = review_file_with_llm(path, model=model)
        except RuntimeError as exc:
            console.print(f"[bold red]LLM review unavailable:[/] {exc}")
            sys.exit(2)
        console.print(f"\n[bold]Semantic Summary:[/] {res.get('summary', '')}")
        for item in res.get("findings", []):
            console.print(f"  [yellow]• Quote:[/]   {item.get('quote', '')}")
            console.print(f"    [red]Issue:[/]   {item.get('issue', '')}")
            console.print(f"    [green]Rewrite:[/] {item.get('rewrite', '')}")
            console.print(f"    [dim]Why:[/]     {item.get('why', '')}")


@main.command("eval")
@click.argument("code_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.argument("doc_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "--candidate",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Optional rewritten doc to compare counterfactually.",
)
@click.option(
    "--llm", is_flag=True, help="Also run a blind LLM comprehension quiz (requires OPENAI_API_KEY)."
)
@click.option("--model", type=str, default=None, help="LLM model name when using --llm.")
@click.option(
    "--format",
    "fmt",
    type=click.Choice(["rich", "json"], case_sensitive=False),
    default="rich",
    show_default=True,
)
def eval_cmd(
    code_file: Path,
    doc_file: Path,
    candidate: Path | None,
    llm: bool,
    model: str | None,
    fmt: str,
) -> None:
    """Counterfactual comprehension eval: test if docs answer code-derived questions."""
    base_res = evaluate_doc_against_code(code_file, doc_file, use_llm=llm, model=model)
    cand_res = (
        evaluate_doc_against_code(code_file, candidate, use_llm=llm, model=model)
        if candidate is not None
        else None
    )

    if fmt == "json":
        payload = {"original": base_res.to_dict()}
        if cand_res is not None:
            payload["candidate"] = cand_res.to_dict()
        click.echo(json.dumps(payload, indent=2))
        return

    table = Table(title=f"DocSense Counterfactual Eval • {code_file.name}", box=box.ROUNDED)
    table.add_column("Metric", style="bold")
    table.add_column(doc_file.name, justify="right")
    if cand_res is not None:
        table.add_column(candidate.name, justify="right")  # type: ignore[union-attr]

    def add_row(label: str, a: str, b: str | None = None) -> None:
        if cand_res is not None:
            table.add_row(label, a, b or "")
        else:
            table.add_row(label, a)

    add_row(
        "Contract questions answered",
        f"{base_res.questions_answered}/{base_res.questions_total} ({base_res.answerability_pct:.1f}%)",
        f"{cand_res.questions_answered}/{cand_res.questions_total} ({cand_res.answerability_pct:.1f}%)"
        if cand_res
        else None,
    )
    add_row(
        "Readability score (/30)",
        f"{base_res.readability_score:.1f}",
        f"{cand_res.readability_score:.1f}" if cand_res else None,
    )
    add_row(
        "Prose words / words per fact",
        f"{base_res.word_count} ({base_res.words_per_fact:.1f}/fact)",
        f"{cand_res.word_count} ({cand_res.words_per_fact:.1f}/fact)" if cand_res else None,
    )
    if llm:
        add_row(
            "LLM blind comprehension",
            f"{base_res.llm_accuracy}%" if base_res.llm_accuracy is not None else "n/a",
            f"{cand_res.llm_accuracy}%"
            if cand_res and cand_res.llm_accuracy is not None
            else "n/a",
        )
    console.print(table)

    if base_res.unanswered:
        console.print("\n[bold]Unanswered code-contract questions (original):[/]")
        for q in base_res.unanswered[:8]:
            console.print(f"  [yellow]•[/] {q.question}")


@main.command()
@click.argument("file_path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "--write",
    is_flag=True,
    help="Write safe plain-English fixes in-place (default is dry-run diff).",
)
def fix(file_path: Path, write: bool) -> None:
    """Preview or apply safe, meaning-preserving plain-English fixes."""
    res = fix_file(file_path, write=write)
    if res.replacements == 0:
        console.print(
            f"[green]No safe automated rewrites needed[/] for {file_path} (score {res.before_score:.1f}/100)."
        )
        return

    console.print(
        f"[bold]{res.replacements} safe rewrite(s)[/] in {file_path} • "
        f"Score: [yellow]{res.before_score:.1f}[/] → [green]{res.after_score:.1f}[/]"
    )
    console.print(res.diff_text)
    if write:
        console.print(f"[green]Updated[/] {file_path}")
    else:
        console.print("[dim]Dry run only. Pass --write to apply these changes.[/]")


@main.command()
@click.option("--force", is_flag=True, help="Overwrite an existing .docsense.yml.")
def init(force: bool) -> None:
    """Create a starter .docsense.yml configuration file in the current directory."""
    dest = Path.cwd() / ".docsense.yml"
    if dest.exists() and not force:
        raise click.ClickException(f"{dest} already exists (pass --force to overwrite).")
    dest.write_text(load_default_yaml_text(), encoding="utf-8")
    console.print(f"[green]Created[/] {dest}")


@main.group()
def skill() -> None:
    """View, locate, or install the bundled agent-agnostic DocSense SKILL.md."""


@skill.command("show")
def skill_show() -> None:
    """Print the bundled agent-agnostic SKILL.md to stdout."""
    click.echo(load_skill_text())


@skill.command("path")
def skill_path() -> None:
    """Print the filesystem path to the bundled SKILL.md."""
    click.echo(str(resolve_skill_source_path()))


@skill.command("install")
@click.option(
    "--target",
    type=click.Choice(["all", *AGENT_TARGETS.keys()], case_sensitive=False),
    default="agents",
    show_default=True,
    help="Agent skill destination (agents, claude, codex, cursor, or all).",
)
@click.option(
    "--project",
    is_flag=True,
    help="Install into the current repo (.agents/skills/docsense/SKILL.md).",
)
@click.option(
    "--dest",
    type=click.Path(path_type=Path),
    default=None,
    help="Custom file or directory destination.",
)
@click.option("--force", is_flag=True, help="Overwrite existing skill file.")
def skill_install(target: str, project: bool, dest: Path | None, force: bool) -> None:
    """Install the DocSense skill for any AI coding agent."""
    try:
        written = install_skill(target=target, dest=dest, project=project, force=force)
    except (FileExistsError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    for out in written:
        console.print(f"[green]Installed DocSense skill to[/] {out}")


if __name__ == "__main__":
    main()
