"""Terminal (Rich), JSON, Markdown, and SARIF reporters for DocSense."""

from __future__ import annotations

import json
from typing import Any

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from docsense import __version__
from docsense.analyzer import ComparisonReport
from docsense.models import RepoReport, Severity


def _score_color(score: float) -> str:
    if score >= 85:
        return "bold green"
    if score >= 70:
        return "bold yellow"
    return "bold red"


def _sev_badge(sev: Severity) -> str:
    if sev == Severity.ERROR:
        return "[bold red]ERR[/]"
    if sev == Severity.WARNING:
        return "[bold yellow]WARN[/]"
    return "[cyan]INFO[/]"


def render_rich_repo(
    report: RepoReport, console: Console, top_n: int = 8, show_files: bool = True
) -> None:
    """Render a concise, scannable Rich report for a repository or file."""
    sc = report.scores
    color = _score_color(sc.total)

    header = (
        f"[{color}]{sc.total:.1f} / 100[/] ({sc.grade})  "
        f"[dim]|[/]  Readability [bold]{sc.readability:.1f}[/]/30  "
        f"Efficiency [bold]{sc.efficiency:.1f}[/]/20  "
        f"Usefulness [bold]{sc.usefulness:.1f}[/]/30  "
        f"Maintainability [bold]{sc.maintainability:.1f}[/]/20\n"
        f"[dim]Scanned {report.files_scanned} files ({report.markdown_files} md, "
        f"{report.python_files} py) • {report.linguistic.word_count:,} prose words • "
        f"{report.elapsed_ms:.0f} ms ({report.linguistic.nlp_backend})[/]"
    )
    console.print(Panel(header, title=f"DocSense • {report.root_path}", border_style="blue"))

    # Paper-grounded linguistic summary
    ling = report.linguistic
    con = report.contracts
    eff = report.efficiency

    m_table = Table(
        title="Key Signals (arXiv:2610.29162 + Contracts)", box=box.SIMPLE, show_header=True
    )
    m_table.add_column("Metric", style="bold")
    m_table.add_column("Value", justify="right")
    m_table.add_column("Notes", style="dim")

    m_table.add_row(
        "Avg / p90 / max sentence words",
        f"{ling.avg_sentence_words:.1f} / {ling.p90_sentence_words:.0f} / {ling.max_sentence_words}",
        "Target avg <= 18, max <= 32",
    )
    m_table.add_row(
        "Norm. dependency distance",
        f"{ling.normalized_dependency_distance:.2f} (raw {ling.avg_dependency_span:.2f})",
        "Length-standardized (~1.0 = normal English)",
    )
    m_table.add_row(
        "Stacked noun compounds",
        f"{ling.stacked_noun_compounds} ({ling.per_100_words(ling.stacked_noun_compounds):.2f}/100w)",
        "Compressed 4+ noun chains",
    )
    m_table.add_row(
        "Reduced object relatives",
        f"{ling.reduced_relatives} ({ling.per_100_words(ling.reduced_relatives):.2f}/100w)",
        "Omitted 'that'/'which' on object clauses",
    )
    m_table.add_row(
        "Denominal verbs",
        f"{ling.denominal_verbs} ({ling.per_100_words(ling.denominal_verbs):.2f}/100w)",
        "Nouns verbed into dense predicates",
    )
    m_table.add_row(
        "Inanimate-agent verbs",
        f"{ling.inanimate_agent_verbs} ({ling.per_100_words(ling.inanimate_agent_verbs):.2f}/100w)",
        "e.g. 'config expects', 'pipeline decides'",
    )
    m_table.add_row(
        "Unusual n-gram ratio",
        f"{ling.unusual_ngram_ratio * 100:.1f}%",
        "Low-frequency adjacent word pairs",
    )
    m_table.add_row(
        "Vague / abstract phrasing",
        f"{ling.vague_abstract_phrases} ({ling.per_100_words(ling.vague_abstract_phrases):.2f}/100w)",
        "Low-severity clarity hint (Efficiency)",
    )
    m_table.add_row(
        "Parenthetical overloads / walls",
        f"{ling.parenthetical_overloads} / {ling.wall_of_text_paragraphs}",
        "Interruptions & >110w paragraphs",
    )
    m_table.add_row(
        "Flesch Reading Ease", f"{ling.flesch_reading_ease:.1f}", "Higher = easier to scan"
    )
    m_table.add_row(
        "Filler / redundant / duplicates",
        f"{eff.filler_intros} / {eff.redundant_docstrings} / {eff.duplicate_blocks}",
        "Signal-to-noise penalties",
    )
    if con.complex_symbols > 0:
        cov = (con.documented_complex_symbols / con.complex_symbols) * 100.0
        m_table.add_row(
            "Complex symbol docstring coverage",
            f"{con.documented_complex_symbols}/{con.complex_symbols} ({cov:.0f}%)",
            f"Stale params: {con.stale_param_docs}",
        )
    if con.links_checked > 0:
        m_table.add_row(
            "Local links checked",
            f"{con.links_checked}",
            f"Broken files: {con.broken_links}, broken anchors: {con.broken_anchors}",
        )

    console.print(m_table)

    # Worst-scoring files table
    if show_files and len(report.file_reports) > 1:
        f_table = Table(title="Lowest-Scoring Files", box=box.SIMPLE)
        f_table.add_column("File", overflow="fold")
        f_table.add_column("Score", justify="right")
        f_table.add_column("Read", justify="right")
        f_table.add_column("Eff", justify="right")
        f_table.add_column("Use", justify="right")
        f_table.add_column("Maint", justify="right")
        f_table.add_column("Words", justify="right")
        f_table.add_column("Issues", justify="right")

        for fr in report.file_reports[:10]:
            c = _score_color(fr.scores.total)
            f_table.add_row(
                fr.file_path,
                f"[{c}]{fr.scores.total:.1f}[/]",
                f"{fr.scores.readability:.1f}",
                f"{fr.scores.efficiency:.1f}",
                f"{fr.scores.usefulness:.1f}",
                f"{fr.scores.maintainability:.1f}",
                f"{fr.linguistic.word_count:,}",
                str(len(fr.findings)),
            )
        console.print(f_table)

    # Top actionable findings
    top = report.top_findings(top_n)
    if top:
        console.print(f"\n[bold]Top {len(top)} Findings (of {len(report.all_findings)} total)[/]")
        for f in top:
            console.print(
                f"  {_sev_badge(f.severity)} [bold]{f.rule_id}[/] "
                f"[cyan]{f.file_path}:{f.line}[/] — {f.message}"
            )
            if f.excerpt:
                console.print(f"      [dim]Before:[/] {f.excerpt}")
            if f.suggestion:
                console.print(f"      [green]Fix:[/]    {f.suggestion}")


def render_rich_comparison(comp: ComparisonReport, console: Console) -> None:
    """Render a side-by-side Rich comparison table for two repos."""
    l_rep, r_rep = comp.left, comp.right
    ll, rl = l_rep.linguistic, r_rep.linguistic
    lc, rc = l_rep.contracts, r_rep.contracts
    le, re_ = l_rep.efficiency, r_rep.efficiency

    table = Table(
        title=f"DocSense Comparison: {comp.left_label} vs {comp.right_label}",
        box=box.ROUNDED,
        show_header=True,
    )
    table.add_column("Metric", style="bold")
    table.add_column(comp.left_label, justify="right")
    table.add_column(comp.right_label, justify="right")
    table.add_column("Delta (L - R)", justify="right")

    def row_num(
        label: str, a: float, b: float, fmt: str = "{:.1f}", higher_is_better: bool = True
    ) -> None:
        diff = a - b
        if abs(diff) < 0.05:
            d_str = "[dim]0.0[/]"
        else:
            good = (diff > 0) if higher_is_better else (diff < 0)
            col = "green" if good else "red"
            sign = "+" if diff > 0 else ""
            d_str = f"[{col}]{sign}{fmt.format(diff)}[/]"
        table.add_row(label, fmt.format(a), fmt.format(b), d_str)

    row_num("Overall Score (/100)", l_rep.scores.total, r_rep.scores.total)
    row_num("  Readability (/30)", l_rep.scores.readability, r_rep.scores.readability)
    row_num("  Efficiency (/20)", l_rep.scores.efficiency, r_rep.scores.efficiency)
    row_num("  Usefulness (/30)", l_rep.scores.usefulness, r_rep.scores.usefulness)
    row_num("  Maintainability (/20)", l_rep.scores.maintainability, r_rep.scores.maintainability)
    table.add_section()
    table.add_row(
        "Files scanned (md / py)",
        f"{l_rep.files_scanned} ({l_rep.markdown_files}/{l_rep.python_files})",
        f"{r_rep.files_scanned} ({r_rep.markdown_files}/{r_rep.python_files})",
        "",
    )
    table.add_row(
        "Prose words",
        f"{ll.word_count:,}",
        f"{rl.word_count:,}",
        f"{ll.word_count - rl.word_count:+,}",
    )
    row_num(
        "Avg sentence words", ll.avg_sentence_words, rl.avg_sentence_words, higher_is_better=False
    )
    row_num(
        "p90 sentence words", ll.p90_sentence_words, rl.p90_sentence_words, higher_is_better=False
    )
    row_num(
        "Norm. dependency dist.",
        ll.normalized_dependency_distance,
        rl.normalized_dependency_distance,
        "{:.2f}",
        higher_is_better=False,
    )
    row_num(
        "Stacked nouns / 100w",
        ll.per_100_words(ll.stacked_noun_compounds),
        rl.per_100_words(rl.stacked_noun_compounds),
        "{:.2f}",
        higher_is_better=False,
    )
    row_num(
        "Denominal verbs / 100w",
        ll.per_100_words(ll.denominal_verbs),
        rl.per_100_words(rl.denominal_verbs),
        "{:.2f}",
        higher_is_better=False,
    )
    row_num(
        "Inanimate-agent / 100w",
        ll.per_100_words(ll.inanimate_agent_verbs),
        rl.per_100_words(rl.inanimate_agent_verbs),
        "{:.2f}",
        higher_is_better=False,
    )
    row_num(
        "Unusual n-grams (%)",
        ll.unusual_ngram_ratio * 100.0,
        rl.unusual_ngram_ratio * 100.0,
        "{:.1f}",
        higher_is_better=False,
    )
    row_num(
        "Vague phrasing / 100w",
        ll.per_100_words(ll.vague_abstract_phrases),
        rl.per_100_words(rl.vague_abstract_phrases),
        "{:.2f}",
        higher_is_better=False,
    )
    row_num(
        "Parenthetical overloads",
        float(ll.parenthetical_overloads),
        float(rl.parenthetical_overloads),
        "{:.0f}",
        higher_is_better=False,
    )
    row_num(
        "Flesch Reading Ease", ll.flesch_reading_ease, rl.flesch_reading_ease, higher_is_better=True
    )
    table.add_section()
    row_num(
        "Filler + redundant + dupes",
        float(le.filler_intros + le.redundant_docstrings + le.duplicate_blocks),
        float(re_.filler_intros + re_.redundant_docstrings + re_.duplicate_blocks),
        "{:.0f}",
        higher_is_better=False,
    )
    row_num(
        "Broken links + anchors",
        float(lc.broken_links + lc.broken_anchors),
        float(rc.broken_links + rc.broken_anchors),
        "{:.0f}",
        higher_is_better=False,
    )
    row_num(
        "Stale param docs",
        float(lc.stale_param_docs),
        float(rc.stale_param_docs),
        "{:.0f}",
        higher_is_better=False,
    )
    row_num(
        "Total findings",
        float(len(l_rep.all_findings)),
        float(len(r_rep.all_findings)),
        "{:.0f}",
        higher_is_better=False,
    )

    console.print(table)


def render_markdown_repo(report: RepoReport, top_n: int = 10) -> str:
    """Render a GitHub-flavored Markdown summary."""
    sc = report.scores
    ling = report.linguistic
    lines = [
        f"# DocSense Report: `{report.root_path}`",
        "",
        f"**Overall: {sc.total:.1f} / 100 ({sc.grade})** — "
        f"Readability `{sc.readability:.1f}/30`, Efficiency `{sc.efficiency:.1f}/20`, "
        f"Usefulness `{sc.usefulness:.1f}/30`, Maintainability `{sc.maintainability:.1f}/20`.",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
        f"| Files scanned | {report.files_scanned} ({report.markdown_files} md, {report.python_files} py) |",
        f"| Prose words | {ling.word_count:,} |",
        f"| Avg / p90 / max sentence words | {ling.avg_sentence_words:.1f} / {ling.p90_sentence_words:.0f} / {ling.max_sentence_words} |",
        f"| Norm. dependency distance | {ling.normalized_dependency_distance:.2f} |",
        f"| Stacked noun compounds | {ling.stacked_noun_compounds} ({ling.per_100_words(ling.stacked_noun_compounds):.2f}/100w) |",
        f"| Denominal verbs | {ling.denominal_verbs} ({ling.per_100_words(ling.denominal_verbs):.2f}/100w) |",
        f"| Inanimate-agent verbs | {ling.inanimate_agent_verbs} ({ling.per_100_words(ling.inanimate_agent_verbs):.2f}/100w) |",
        f"| Unusual n-gram ratio | {ling.unusual_ngram_ratio * 100:.1f}% |",
        f"| Vague / abstract phrasing | {ling.vague_abstract_phrases} ({ling.per_100_words(ling.vague_abstract_phrases):.2f}/100w) |",
        f"| Flesch Reading Ease | {ling.flesch_reading_ease:.1f} |",
        f"| Broken links / anchors | {report.contracts.broken_links} / {report.contracts.broken_anchors} |",
        "",
        f"## Top {top_n} Findings",
        "",
    ]
    for f in report.top_findings(top_n):
        lines.append(f"- **{f.rule_id}** (`{f.file_path}:{f.line}`): {f.message}")
        if f.suggestion:
            lines.append(f"  - *Fix:* {f.suggestion}")
    return "\n".join(lines) + "\n"


def render_sarif(report: RepoReport) -> str:
    """Render SARIF 2.1.0 JSON for GitHub Code Scanning / CI integration."""
    level_map = {
        Severity.ERROR: "error",
        Severity.WARNING: "warning",
        Severity.INFO: "note",
    }
    results: list[dict[str, Any]] = []
    for f in report.all_findings:
        msg = f.message
        if f.suggestion:
            msg = f"{msg} Suggestion: {f.suggestion}"
        results.append(
            {
                "ruleId": f.rule_id,
                "level": level_map[f.severity],
                "message": {"text": msg},
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {"uri": f.file_path},
                            "region": {"startLine": max(1, f.line)},
                        }
                    }
                ],
            }
        )

    sarif = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "DocSense",
                        "version": __version__,
                        "informationUri": "https://github.com/Spiruel/docsense",
                    }
                },
                "results": results,
            }
        ],
    }
    return json.dumps(sarif, indent=2)
