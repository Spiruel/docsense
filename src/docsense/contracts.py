"""Documentation type checker & maintainability validator (Dimensions C & D).

Verifies that documentation satisfies the information contract implied by code
and remains consistent with the repository (links, anchors, signatures, raises).
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from docsense.config import DocSenseConfig
from docsense.models import ContractMetrics, Dimension, Finding, Severity
from docsense.parser import MarkdownDocument, PythonDocument, github_slug

_UI_ANCHOR_PREFIXES = ("tab-panel-", "__tabbed_", "fn-", "fnref-")

# Patterns for extracting documented parameter names from Google / NumPy / Sphinx docstrings
_SPHINX_PARAM_RE = re.compile(r":param\s+(?:[\w\[\], |]+\s+)?(\w+)\s*:")
_GOOGLE_ARGS_HEADER_RE = re.compile(r"^\s*(?:Args|Arguments|Parameters)\s*:?\s*$", re.MULTILINE)
_GOOGLE_PARAM_LINE_RE = re.compile(r"^\s{1,8}(\*{0,2}\w+)\s*(?:\([^)]+\))?\s*:")
_RAISES_SECTION_RE = re.compile(r"\b(?:Raises|Throws|Errors?)\s*:|:raises?\b", re.IGNORECASE)
_RETURNS_SECTION_RE = re.compile(r"\b(?:Returns?|Yields?)\s*:|:returns?\b", re.IGNORECASE)


def _extract_documented_params(docstring: str) -> set[str]:
    """Extract parameter names explicitly documented in Google/NumPy/Sphinx style."""
    documented: set[str] = set()
    for m in _SPHINX_PARAM_RE.finditer(docstring):
        documented.add(m.group(1))

    m_hdr = _GOOGLE_ARGS_HEADER_RE.search(docstring)
    if m_hdr:
        tail = docstring[m_hdr.end() :]
        for line in tail.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if re.match(
                r"^(?:Returns?|Yields?|Raises|Notes?|Examples?|Attributes?)\s*:?$", stripped
            ):
                break
            if re.match(r"^[-=]{3,}$", stripped):
                continue
            pm = _GOOGLE_PARAM_LINE_RE.match(line)
            if pm:
                documented.add(pm.group(1).lstrip("*"))
            else:
                # NumPy style: "param_name : type"
                nm = re.match(r"^\s*(\w+)\s+:\s+\S+", line)
                if nm:
                    documented.add(nm.group(1))
    return documented


def analyze_python_contracts(
    doc: PythonDocument,
    config: DocSenseConfig,
) -> tuple[ContractMetrics, list[Finding]]:
    """Run documentation type-checking on Python public symbols."""
    metrics = ContractMetrics()
    findings: list[Finding] = []

    if doc.syntax_error:
        findings.append(
            Finding(
                rule_id="DS400",
                dimension=Dimension.MAINTAINABILITY,
                severity=Severity.ERROR,
                file_path=doc.path,
                line=1,
                message=f"Could not parse Python AST: {doc.syntax_error}",
            )
        )
        return metrics, findings

    file_name = Path(doc.path).name
    is_test_file = (
        file_name.startswith("test_")
        or file_name.endswith("_test.py")
        or file_name == "conftest.py"
    )

    for sym in doc.symbols:
        if sym.kind == "module":
            continue
        if not sym.is_public:
            continue
        if is_test_file and sym.name.startswith("test_"):
            continue

        metrics.public_symbols += 1

        # DS306: Undocumented API route handler (FastAPI/Flask/Starlette)
        if sym.is_route_handler and not sym.docstring:
            findings.append(
                Finding(
                    rule_id="DS306",
                    dimension=Dimension.USEFULNESS,
                    severity=Severity.WARNING,
                    file_path=doc.path,
                    line=sym.line,
                    message=f"API route handler `{sym.qualname}` lacks a docstring.",
                    suggestion="Document the endpoint's purpose, request/response contract, and error status codes.",
                    why="HTTP endpoints are public contracts consumed across services and OpenAPI docs.",
                )
            )

        # DS308: Undocumented Pydantic schema with >= 4 fields
        if (
            sym.is_pydantic_model
            and sym.pydantic_field_count >= 4
            and not sym.docstring
            and not sym.pydantic_has_field_descriptions
        ):
            findings.append(
                Finding(
                    rule_id="DS308",
                    dimension=Dimension.USEFULNESS,
                    severity=Severity.INFO,
                    file_path=doc.path,
                    line=sym.line,
                    message=(
                        f"Pydantic model `{sym.qualname}` has {sym.pydantic_field_count} fields "
                        "with neither a class docstring nor `Field(description=...)`."
                    ),
                    suggestion="Add a brief docstring or Field descriptions for non-obvious fields.",
                    why="Data schemas define API and config contracts; field semantics are rarely obvious from types alone.",
                )
            )

        is_complex = sym.kind in ("function", "method") and (
            sym.complexity >= config.min_complexity_for_docstring
            or len(sym.params) >= config.min_params_for_doc
            or bool(sym.raises)
        )

        if is_complex:
            metrics.complex_symbols += 1
            if sym.docstring:
                metrics.documented_complex_symbols += 1
            else:
                reasons: list[str] = []
                if sym.complexity >= config.min_complexity_for_docstring:
                    reasons.append(f"complexity={sym.complexity}")
                if len(sym.params) >= config.min_params_for_doc:
                    reasons.append(f"{len(sym.params)} params")
                if sym.raises:
                    reasons.append(f"raises {', '.join(sym.raises[:2])}")
                if sym.has_side_effects:
                    reasons.append("has side effects")
                findings.append(
                    Finding(
                        rule_id="DS301",
                        dimension=Dimension.USEFULNESS,
                        severity=Severity.WARNING,
                        file_path=doc.path,
                        line=sym.line,
                        message=(
                            f"Non-trivial public {sym.kind} `{sym.qualname}` lacks a docstring "
                            f"({', '.join(reasons)})."
                        ),
                        suggestion=(
                            "Add a concise docstring stating its purpose, assumptions, "
                            "side effects, and failure modes."
                        ),
                        why="Complex public interfaces require an explicit contract so callers don't have to read the implementation.",
                    )
                )
                continue

        if not sym.docstring:
            continue

        if ">>>" in sym.docstring or "```" in sym.docstring or "Example" in sym.docstring:
            metrics.has_examples = True

        # Only check parameter/raises/return contracts on functions & methods
        if sym.kind not in ("function", "method"):
            continue

        doc_params = _extract_documented_params(sym.docstring)
        actual_params = set(sym.params)

        # Stale parameter names in docstring (signature drift!)
        stale = sorted(doc_params - actual_params)
        if stale:
            metrics.stale_param_docs += len(stale)
            findings.append(
                Finding(
                    rule_id="DS401",
                    dimension=Dimension.MAINTAINABILITY,
                    severity=Severity.ERROR,
                    file_path=doc.path,
                    line=sym.docstring_line or sym.line,
                    message=(
                        f"Docstring for `{sym.qualname}` documents removed/renamed parameter(s): "
                        f"{', '.join(stale)}."
                    ),
                    suggestion=f"Update the docstring parameters to match the signature ({', '.join(sym.params) or 'none'}).",
                    why="Outdated parameter docs actively mislead callers.",
                )
            )

        # Missing parameter docs when the author started an Args section
        if doc_params:
            missing = sorted(actual_params - doc_params)
            if missing:
                metrics.missing_param_docs += len(missing)
                findings.append(
                    Finding(
                        rule_id="DS302",
                        dimension=Dimension.USEFULNESS,
                        severity=Severity.WARNING,
                        file_path=doc.path,
                        line=sym.docstring_line or sym.line,
                        message=(
                            f"Docstring for `{sym.qualname}` omits parameter(s): "
                            f"{', '.join(missing)}."
                        ),
                        suggestion=f"Document {', '.join(missing)} in the Args section.",
                        why="Partial parameter lists create false confidence that the contract is complete.",
                    )
                )

        # Undocumented explicit exceptions on non-trivial public functions
        if sym.raises and is_complex:
            ds_lower = sym.docstring.lower()
            has_raises_doc = bool(_RAISES_SECTION_RE.search(sym.docstring)) or any(
                exc.lower() in ds_lower for exc in sym.raises
            )
            if not has_raises_doc:
                metrics.missing_raises_docs += 1
                findings.append(
                    Finding(
                        rule_id="DS303",
                        dimension=Dimension.USEFULNESS,
                        severity=Severity.INFO,
                        file_path=doc.path,
                        line=sym.docstring_line or sym.line,
                        message=(
                            f"`{sym.qualname}` raises {', '.join(sym.raises)} "
                            "without mentioning failure modes in its docstring."
                        ),
                        suggestion=f"Briefly note when {', '.join(sym.raises)} is raised.",
                        why="Callers need to know failure modes to handle errors safely.",
                    )
                )

        # Missing return explanation on complex functions without return type annotation
        if (
            sym.has_return_value
            and is_complex
            and sym.return_annotation is None
            and not _RETURNS_SECTION_RE.search(sym.docstring)
            and "return" not in sym.docstring.lower()
        ):
            metrics.missing_return_docs += 1
            findings.append(
                Finding(
                    rule_id="DS304",
                    dimension=Dimension.USEFULNESS,
                    severity=Severity.INFO,
                    file_path=doc.path,
                    line=sym.docstring_line or sym.line,
                    message=f"`{sym.qualname}` returns a value with neither a return annotation nor return docs.",
                    suggestion="Add a return type annotation and/or state what the return value represents.",
                    why="Untyped, undocumented return values force readers into the function body.",
                )
            )

    return metrics, findings


def _normalize_anchor(anchor: str) -> str:
    """Normalize an anchor for resilient comparison (tolerates trailing emoji hyphens)."""
    return re.sub(r"[^a-z0-9]+", "", anchor.lower())


def analyze_markdown_contracts(
    doc: MarkdownDocument,
    repo_root: Path,
    headings_index: dict[Path, set[str]],
) -> tuple[ContractMetrics, list[Finding]]:
    """Check Markdown structure, examples, and local link/anchor integrity."""
    metrics = ContractMetrics()
    findings: list[Finding] = []

    metrics.has_examples = doc.code_block_count > 0
    metrics.has_structured_headings = len(doc.headings) >= 2

    doc_path = Path(doc.path).resolve()
    doc_dir = doc_path.parent

    # Check if a long markdown file lacks headings or examples
    if doc.prose_lines >= 40 and not metrics.has_structured_headings:
        findings.append(
            Finding(
                rule_id="DS305",
                dimension=Dimension.USEFULNESS,
                severity=Severity.WARNING,
                file_path=doc.path,
                line=1,
                message="Long Markdown document has fewer than 2 headings.",
                suggestion="Add descriptive section headings so developers can jump straight to what they need.",
                why="Scannable headings dramatically cut time-to-answer.",
            )
        )

    # Validate local links and heading anchors
    for link in doc.links:
        target = link.target.strip()
        if not target or target.startswith(("http://", "https://", "mailto:", "tel:", "data:")):
            continue

        metrics.links_checked += 1

        if "#" in target:
            path_part, anchor = target.split("#", 1)
        else:
            path_part, anchor = target, ""

        # Strip query params if any
        path_part = path_part.split("?", 1)[0]

        if not path_part:
            target_file = doc_path
        else:
            if path_part.startswith("/"):
                target_file = (repo_root / path_part.lstrip("/")).resolve()
            else:
                target_file = (doc_dir / path_part).resolve()

            if not target_file.exists():
                metrics.broken_links += 1
                findings.append(
                    Finding(
                        rule_id="DS402",
                        dimension=Dimension.MAINTAINABILITY,
                        severity=Severity.ERROR,
                        file_path=doc.path,
                        line=link.line,
                        message=f"Broken local link: `[{link.label}]({target})` (target does not exist).",
                        suggestion="Fix the relative path or remove the dead link.",
                        why="Broken links undermine trust in the rest of the documentation.",
                    )
                )
                continue

        if anchor and target_file.suffix.lower() == ".md":
            if anchor.lower().startswith(_UI_ANCHOR_PREFIXES):
                continue
            known_slugs = headings_index.get(target_file)
            if known_slugs is not None:
                norm_target = _normalize_anchor(anchor)
                norm_known = {_normalize_anchor(s) for s in known_slugs}
                if anchor.lower() not in known_slugs and norm_target not in norm_known:
                    metrics.broken_anchors += 1
                    findings.append(
                        Finding(
                            rule_id="DS403",
                            dimension=Dimension.MAINTAINABILITY,
                            severity=Severity.WARNING,
                            file_path=doc.path,
                            line=link.line,
                            message=(
                                f"Broken heading anchor `#{anchor}` in `[{link.label}]({target})`."
                            ),
                            suggestion="Update the anchor to match an existing heading slug.",
                            why="Stale anchors leave readers stranded at the top of long files.",
                        )
                    )

    return metrics, findings


def build_headings_index(md_docs: list[MarkdownDocument]) -> dict[Path, set[str]]:
    """Map resolved Markdown file paths to their heading anchor slugs."""
    index: dict[Path, set[str]] = {}
    for doc in md_docs:
        slugs = {slug.lower() for _, _, slug in doc.headings}
        # Also include raw github_slug forms
        slugs.update(github_slug(text).lower() for _, text, _ in doc.headings)
        index[Path(doc.path).resolve()] = slugs
    return index


def check_markdown_code_symbols(
    md_docs: list[MarkdownDocument],
    py_docs: list[PythonDocument],
    repo_root: Path,
) -> list[Finding]:
    """Verify `from <local_pkg> import <Symbol>` in Markdown Python blocks against repo AST."""
    if not md_docs or not py_docs:
        return []

    # Build map of local package top-level names & all defined public symbol names
    local_pkgs: set[str] = set()
    defined_symbols: set[str] = set()
    for pdoc in py_docs:
        p = Path(pdoc.path).resolve()
        try:
            rel = p.relative_to(repo_root)
            parts = list(rel.parts)
            if parts and parts[0] == "src":
                parts = parts[1:]
            if parts:
                local_pkgs.add(parts[0].removesuffix(".py"))
                for part in parts:
                    local_pkgs.add(part.removesuffix(".py"))
        except ValueError:
            pass
        for sym in pdoc.symbols:
            defined_symbols.add(sym.name)

    findings: list[Finding] = []
    for mdoc in md_docs:
        try:
            rel_md = str(Path(mdoc.path).resolve().relative_to(repo_root))
        except ValueError:
            rel_md = mdoc.path

        for blk in mdoc.code_blocks:
            if blk.lang not in ("python", "py"):
                continue
            try:
                tree = ast.parse(blk.content)
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module:
                    top = node.module.split(".")[0]
                    if top not in local_pkgs:
                        continue
                    for alias in node.names:
                        if alias.name == "*":
                            continue
                        if alias.name not in defined_symbols and alias.name not in local_pkgs:
                            findings.append(
                                Finding(
                                    rule_id="DS404",
                                    dimension=Dimension.MAINTAINABILITY,
                                    severity=Severity.WARNING,
                                    file_path=rel_md,
                                    line=blk.line + getattr(node, "lineno", 1) - 1,
                                    message=(
                                        f"Code example imports `{alias.name}` from `{node.module}`, "
                                        "which was not found in the repository AST."
                                    ),
                                    suggestion="Update the example to match the current public API.",
                                    why="Outdated code examples fail immediately when copied by developers.",
                                )
                            )
    return findings


def check_undocumented_env_vars(
    py_docs: list[PythonDocument],
    md_docs: list[MarkdownDocument],
    repo_root: Path,
    max_findings: int = 10,
) -> list[Finding]:
    """Flag environment variables read in Python code that aren't mentioned in docs or .env.example."""
    if not py_docs or not md_docs:
        return []

    doc_corpus_parts = [m.raw_text for m in md_docs]
    for env_ex in (".env.example", ".env.sample", ".env.template"):
        p = repo_root / env_ex
        if p.is_file():
            doc_corpus_parts.append(p.read_text(encoding="utf-8", errors="replace"))
    doc_corpus = "\n".join(doc_corpus_parts)

    # Ignore standard OS / CI / Python runtime env vars
    std_vars = {
        "PATH",
        "HOME",
        "USER",
        "SHELL",
        "PWD",
        "TMPDIR",
        "TEMP",
        "TMP",
        "CI",
        "GITHUB_ACTIONS",
        "GITHUB_TOKEN",
        "PYTHONPATH",
        "VIRTUAL_ENV",
        "TERM",
        "NO_COLOR",
        "FORCE_COLOR",
        "DEBUG",
        "LOG_LEVEL",
        "PORT",
        "HOST",
    }

    findings: list[Finding] = []
    seen: set[str] = set()
    for pdoc in py_docs:
        fname = Path(pdoc.path).name
        if fname.startswith("test_") or fname.endswith("_test.py"):
            continue
        try:
            rel_py = str(Path(pdoc.path).resolve().relative_to(repo_root))
        except ValueError:
            rel_py = pdoc.path

        for var, lineno in pdoc.env_vars:
            if var in std_vars or var in seen:
                continue
            seen.add(var)
            if var not in doc_corpus:
                findings.append(
                    Finding(
                        rule_id="DS307",
                        dimension=Dimension.USEFULNESS,
                        severity=Severity.INFO,
                        file_path=rel_py,
                        line=lineno,
                        message=f"Environment variable `{var}` is read in code but not documented in Markdown or `.env.example`.",
                        suggestion=f"Document `{var}` (purpose, default, required?) in README.md or `.env.example`.",
                        why="Undocumented environment variables are a top cause of setup and deployment failures.",
                    )
                )
                if len(findings) >= max_findings:
                    return findings
    return findings
