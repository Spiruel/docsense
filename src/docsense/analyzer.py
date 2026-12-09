"""Fast repository scanner, file analyzer, and repo-vs-repo comparator."""

from __future__ import annotations

import fnmatch
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from docsense.config import DocSenseConfig, load_config
from docsense.contracts import (
    analyze_markdown_contracts,
    analyze_python_contracts,
    build_headings_index,
    check_markdown_code_symbols,
    check_undocumented_env_vars,
)
from docsense.efficiency import analyze_efficiency, find_cross_file_duplicates
from docsense.linguistic import analyze_linguistics
from docsense.models import (
    ContractMetrics,
    EfficiencyMetrics,
    FileReport,
    LinguisticMetrics,
    RepoReport,
)
from docsense.parser import (
    MarkdownDocument,
    ProseBlock,
    PythonDocument,
    parse_markdown,
    parse_python,
)
from docsense.scoring import score_file


def _load_gitignore_patterns(root: Path) -> list[str]:
    gi = root / ".gitignore"
    if not gi.is_file():
        return []
    patterns: list[str] = []
    for line in gi.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or s.startswith("!"):
            continue
        patterns.append(s.rstrip("/"))
    return patterns


def _is_ignored(rel_path: str, name: str, patterns: list[str]) -> bool:
    for pat in patterns:
        if name == pat or fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(rel_path, pat):
            return True
        if "/" in pat and fnmatch.fnmatch(rel_path, f"*{pat}*"):
            return True
    return False


def discover_files(
    target: Path,
    config: DocSenseConfig,
    only_extensions: set[str] | None = None,
) -> list[Path]:
    """Discover Markdown and Python files while skipping ignored dirs fast."""
    exts = only_extensions or set(config.include_extensions)
    if target.is_file():
        return [target] if target.suffix.lower() in exts else []

    ignore_patterns = list(config.ignore) + _load_gitignore_patterns(target)
    found: list[Path] = []

    for dirpath, dirnames, filenames in os.walk(target):
        rel_dir = os.path.relpath(dirpath, target)
        # Prune ignored directories in-place so os.walk never descends into them
        dirnames[:] = [
            d
            for d in dirnames
            if not _is_ignored(
                d if rel_dir == "." else f"{rel_dir}/{d}",
                d,
                ignore_patterns,
            )
        ]
        for fname in filenames:
            ext = os.path.splitext(fname)[1].lower()
            if ext not in exts:
                continue
            rel_file = fname if rel_dir == "." else f"{rel_dir}/{fname}"
            if _is_ignored(rel_file, fname, ignore_patterns):
                continue
            found.append(Path(dirpath) / fname)

    return sorted(found)


def _aggregate_linguistics(reports: list[FileReport]) -> LinguisticMetrics:
    agg = LinguisticMetrics()
    total_words = sum(r.linguistic.word_count for r in reports)
    if total_words == 0:
        return agg

    agg.word_count = total_words
    agg.sentence_count = sum(r.linguistic.sentence_count for r in reports)
    agg.paragraph_count = sum(r.linguistic.paragraph_count for r in reports)
    agg.stacked_noun_compounds = sum(r.linguistic.stacked_noun_compounds for r in reports)
    agg.reduced_relatives = sum(r.linguistic.reduced_relatives for r in reports)
    agg.denominal_verbs = sum(r.linguistic.denominal_verbs for r in reports)
    agg.inanimate_agent_verbs = sum(r.linguistic.inanimate_agent_verbs for r in reports)
    agg.vague_abstract_phrases = sum(r.linguistic.vague_abstract_phrases for r in reports)
    agg.passive_voice_count = sum(r.linguistic.passive_voice_count for r in reports)
    agg.parenthetical_overloads = sum(r.linguistic.parenthetical_overloads for r in reports)
    agg.wall_of_text_paragraphs = sum(r.linguistic.wall_of_text_paragraphs for r in reports)
    agg.max_sentence_words = max((r.linguistic.max_sentence_words for r in reports), default=0)
    agg.max_clause_depth = max((r.linguistic.max_clause_depth for r in reports), default=0)
    agg.nlp_backend = reports[0].linguistic.nlp_backend

    # Word-weighted averages for continuous metrics
    agg.avg_sentence_words = (
        sum(r.linguistic.avg_sentence_words * r.linguistic.word_count for r in reports)
        / total_words
    )
    agg.p90_sentence_words = (
        sum(r.linguistic.p90_sentence_words * r.linguistic.word_count for r in reports)
        / total_words
    )
    agg.avg_dependency_span = (
        sum(r.linguistic.avg_dependency_span * r.linguistic.word_count for r in reports)
        / total_words
    )
    agg.normalized_dependency_distance = (
        sum(r.linguistic.normalized_dependency_distance * r.linguistic.word_count for r in reports)
        / total_words
    )
    agg.unusual_ngram_ratio = (
        sum(r.linguistic.unusual_ngram_ratio * r.linguistic.word_count for r in reports)
        / total_words
    )
    agg.flesch_reading_ease = (
        sum(r.linguistic.flesch_reading_ease * r.linguistic.word_count for r in reports)
        / total_words
    )
    return agg


def _aggregate_efficiency(reports: list[FileReport], duplicate_count: int) -> EfficiencyMetrics:
    eff = EfficiencyMetrics(
        filler_intros=sum(r.efficiency.filler_intros for r in reports),
        redundant_docstrings=sum(r.efficiency.redundant_docstrings for r in reports),
        duplicate_blocks=duplicate_count,
        hedge_words=sum(r.efficiency.hedge_words for r in reports),
    )
    ratios = [
        r.efficiency.prose_to_code_ratio for r in reports if r.efficiency.prose_to_code_ratio > 0
    ]
    if ratios:
        eff.prose_to_code_ratio = sum(ratios) / len(ratios)
    return eff


def _aggregate_contracts(reports: list[FileReport]) -> ContractMetrics:
    return ContractMetrics(
        public_symbols=sum(r.contracts.public_symbols for r in reports),
        complex_symbols=sum(r.contracts.complex_symbols for r in reports),
        documented_complex_symbols=sum(r.contracts.documented_complex_symbols for r in reports),
        missing_param_docs=sum(r.contracts.missing_param_docs for r in reports),
        stale_param_docs=sum(r.contracts.stale_param_docs for r in reports),
        missing_raises_docs=sum(r.contracts.missing_raises_docs for r in reports),
        missing_return_docs=sum(r.contracts.missing_return_docs for r in reports),
        links_checked=sum(r.contracts.links_checked for r in reports),
        broken_links=sum(r.contracts.broken_links for r in reports),
        broken_anchors=sum(r.contracts.broken_anchors for r in reports),
        has_examples=any(r.contracts.has_examples for r in reports),
        has_structured_headings=any(r.contracts.has_structured_headings for r in reports),
    )


def get_git_changed_files(repo_root: Path, git_ref: str) -> list[Path]:
    """Return existing files added/copied/modified/renamed relative to `git_ref`."""
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "diff", "--name-only", "--diff-filter=ACMR", git_ref],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git diff failed for '{git_ref}': {proc.stderr.strip()}")
    paths: list[Path] = []
    for line in proc.stdout.splitlines():
        rel = line.strip()
        if not rel:
            continue
        p = (repo_root / rel).resolve()
        if p.is_file():
            paths.append(p)
    return sorted(paths)


def scan_path(
    target: Path,
    config: DocSenseConfig | None = None,
    only_extensions: set[str] | None = None,
    max_workers: int | None = None,
    explicit_files: list[Path] | None = None,
) -> RepoReport:
    """Scan a file, explicit file list, or repository and produce a RepoReport."""
    t0 = time.perf_counter()
    resolved = target.resolve()
    root = resolved if resolved.is_dir() else resolved.parent
    cfg = config or load_config(root)

    if explicit_files is not None:
        exts = only_extensions or set(cfg.include_extensions)
        files = sorted(
            {p.resolve() for p in explicit_files if p.is_file() and p.suffix.lower() in exts}
        )
    else:
        files = discover_files(resolved, cfg, only_extensions=only_extensions)
    md_paths = [p for p in files if p.suffix.lower() == ".md"]
    py_paths = [p for p in files if p.suffix.lower() == ".py"]

    workers = max_workers or min(8, (os.cpu_count() or 4))

    # Phase 1: Parse Markdown & Python files in parallel
    with ThreadPoolExecutor(max_workers=workers) as pool:
        md_docs: list[MarkdownDocument] = list(pool.map(parse_markdown, md_paths))
        py_docs: list[PythonDocument] = list(pool.map(parse_python, py_paths))

    headings_index = build_headings_index(md_docs)

    def _rel(p: str) -> str:
        try:
            return str(Path(p).resolve().relative_to(root))
        except ValueError:
            return p

    def _analyze_md(doc: MarkdownDocument) -> tuple[FileReport, str, list[ProseBlock]]:
        rel = _rel(doc.path)
        ling, f_ling = analyze_linguistics(doc.prose_blocks, rel, cfg)
        eff, f_eff = analyze_efficiency(doc.prose_blocks, rel, doc.prose_lines, doc.code_lines)
        con, f_con = analyze_markdown_contracts(doc, root, headings_index)
        for f in f_con:
            f.file_path = rel
        scores = score_file("markdown", ling, eff, con, cfg)
        return (
            FileReport(
                file_path=rel,
                file_type="markdown",
                scores=scores,
                linguistic=ling,
                efficiency=eff,
                contracts=con,
                findings=[*f_ling, *f_eff, *f_con],
            ),
            rel,
            doc.prose_blocks,
        )

    def _analyze_py(doc: PythonDocument) -> tuple[FileReport, str, list[ProseBlock]]:
        rel = _rel(doc.path)
        ling, f_ling = analyze_linguistics(doc.prose_blocks, rel, cfg)
        eff, f_eff = analyze_efficiency(
            doc.prose_blocks, rel, doc.prose_lines, doc.code_lines, symbols=doc.symbols
        )
        con, f_con = analyze_python_contracts(doc, cfg)
        for f in f_con:
            f.file_path = rel
        scores = score_file("python", ling, eff, con, cfg)
        return (
            FileReport(
                file_path=rel,
                file_type="python",
                scores=scores,
                linguistic=ling,
                efficiency=eff,
                contracts=con,
                findings=[*f_ling, *f_eff, *f_con],
            ),
            rel,
            doc.prose_blocks,
        )

    # Phase 2: Analyze files in parallel
    with ThreadPoolExecutor(max_workers=workers) as pool:
        md_results = list(pool.map(_analyze_md, md_docs))
        py_results = list(pool.map(_analyze_py, py_docs))

    file_reports: list[FileReport] = []
    prose_by_file: dict[str, list[ProseBlock]] = {}
    for fr, rel, blks in [*md_results, *py_results]:
        file_reports.append(fr)
        if blks:
            prose_by_file[rel] = blks

    # Phase 3: Cross-file duplicate detection + v2 repo contracts (symbols & env vars)
    cross_findings = find_cross_file_duplicates(prose_by_file)
    if explicit_files is None:
        cross_findings.extend(check_markdown_code_symbols(md_docs, py_docs, root))
        cross_findings.extend(check_undocumented_env_vars(py_docs, md_docs, root))

    agg_ling = _aggregate_linguistics(file_reports)
    agg_eff = _aggregate_efficiency(file_reports, duplicate_count=len(cross_findings))
    agg_con = _aggregate_contracts(file_reports)

    mode = "repo"
    if len(md_paths) > 0 and len(py_paths) == 0:
        mode = "markdown"
    elif len(py_paths) > 0 and len(md_paths) == 0:
        mode = "python"

    agg_scores = score_file(
        mode, agg_ling, agg_eff, agg_con, cfg, md_file_count=max(1, len(md_paths))
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    # Sort file reports worst-first so problems surface immediately
    file_reports.sort(key=lambda r: (r.scores.total, r.file_path))

    return RepoReport(
        root_path=str(resolved),
        files_scanned=len(file_reports),
        markdown_files=len(md_paths),
        python_files=len(py_paths),
        elapsed_ms=elapsed_ms,
        scores=agg_scores,
        linguistic=agg_ling,
        efficiency=agg_eff,
        contracts=agg_con,
        file_reports=file_reports,
        cross_file_findings=cross_findings,
    )


@dataclass(slots=True)
class ComparisonReport:
    left_label: str
    right_label: str
    left: RepoReport
    right: RepoReport

    def to_dict(self) -> dict[str, object]:
        return {
            "left_label": self.left_label,
            "right_label": self.right_label,
            "left": self.left.to_dict(),
            "right": self.right.to_dict(),
            "delta_total": round(self.left.scores.total - self.right.scores.total, 1),
        }


def compare_paths(
    path_a: Path,
    path_b: Path,
    only_extensions: set[str] | None = None,
) -> ComparisonReport:
    """Scan two repositories or files and return a side-by-side comparison."""
    rep_a = scan_path(path_a, only_extensions=only_extensions)
    rep_b = scan_path(path_b, only_extensions=only_extensions)
    return ComparisonReport(
        left_label=path_a.resolve().name,
        right_label=path_b.resolve().name,
        left=rep_a,
        right=rep_b,
    )
