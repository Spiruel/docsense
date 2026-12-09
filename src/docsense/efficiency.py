"""Information efficiency & signal-to-noise analysis (Dimension B)."""

from __future__ import annotations

import hashlib
import re

from docsense.models import Dimension, EfficiencyMetrics, Finding, Severity
from docsense.parser import ProseBlock, PythonSymbol

_FILLER_INTROS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            r"^\s*in\s+this\s+(?:section|document|guide|readme|file),?\s+we\s+(?:will\s+)?(?:discuss|cover|explore|describe|explain|look\s+at)\b",
            re.IGNORECASE,
        ),
        "Start directly with the information instead of announcing what the section will cover.",
    ),
    (
        re.compile(
            r"^\s*this\s+(?:document|section|guide|readme|module)\s+(?:provides\s+an\s+overview\s+of|is\s+designed\s+to|aims\s+to\s+provide)\b",
            re.IGNORECASE,
        ),
        "State what the component does in one direct sentence.",
    ),
    (
        re.compile(
            r"^\s*(?:in\s+conclusion|to\s+summarize|to\s+sum\s+up|as\s+(?:mentioned|noted|discussed)\s+(?:above|earlier|previously))\b",
            re.IGNORECASE,
        ),
        "Remove meta-commentary; link to the earlier section if needed.",
    ),
    (
        re.compile(
            r"^\s*(?:note\s+that\s+it\s+is\s+important\s+to|it\s+is\s+worth\s+noting\s+that|please\s+note\s+that)\b",
            re.IGNORECASE,
        ),
        "Drop the throat-clearing phrase and state the fact directly.",
    ),
]

_HEDGE_WORDS_RE = re.compile(
    r"\b(?:basically|essentially|obviously|clearly|simply\s+put|needless\s+to\s+say|as\s+you\s+can\s+see)\b",
    re.IGNORECASE,
)

_SPLIT_IDENT_RE = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?=[A-Z]|$)|\d+")
_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "to",
        "for",
        "of",
        "in",
        "on",
        "with",
        "by",
        "from",
        "and",
        "or",
        "is",
        "are",
        "this",
        "that",
        "it",
        "be",
        "all",
        "new",
        "given",
        "current",
        "function",
        "method",
        "class",
        "helper",
        "returns",
        "return",
        "gets",
        "get",
        "sets",
        "set",
        "does",
        "performs",
        "executes",
        "runs",
    }
)


def _ident_tokens(name: str) -> set[str]:
    parts: set[str] = set()
    for seg in name.split("_"):
        for tok in _SPLIT_IDENT_RE.findall(seg):
            low = tok.lower()
            if len(low) > 1:
                parts.add(low)
    return parts


def _is_redundant_docstring(sym: PythonSymbol) -> bool:
    """Detect one-line docstrings that only restate the function/class name."""
    if not sym.docstring or sym.kind == "module":
        return False
    lines = [ln.strip() for ln in sym.docstring.splitlines() if ln.strip()]
    if len(lines) != 1:
        return False
    words = [w.lower() for w in re.findall(r"[A-Za-z]+", lines[0])]
    if len(words) > 9:
        return False

    content_words = {w for w in words if w not in _STOPWORDS and len(w) > 1}
    if not content_words:
        return True

    ident_words = _ident_tokens(sym.name)

    # Strip trailing 's'/'ed'/'ing' for stem comparison
    def stem(w: str) -> str:
        for suf in ("ing", "ed", "es", "s"):
            if w.endswith(suf) and len(w) > len(suf) + 2:
                return w[: -len(suf)]
        return w

    ident_stems = {stem(w) for w in ident_words}
    novel = [w for w in content_words if stem(w) not in ident_stems]
    return len(novel) == 0


def analyze_efficiency(
    blocks: list[ProseBlock],
    file_path: str,
    prose_lines: int,
    code_lines: int,
    symbols: list[PythonSymbol] | None = None,
) -> tuple[EfficiencyMetrics, list[Finding]]:
    """Evaluate signal-to-noise, filler prose, and redundant docstrings."""
    metrics = EfficiencyMetrics()
    findings: list[Finding] = []

    if code_lines > 0:
        metrics.prose_to_code_ratio = prose_lines / code_lines

    for block in blocks:
        for pat, suggestion in _FILLER_INTROS:
            m = pat.search(block.text)
            if m:
                metrics.filler_intros += 1
                findings.append(
                    Finding(
                        rule_id="DS201",
                        dimension=Dimension.EFFICIENCY,
                        severity=Severity.WARNING,
                        file_path=file_path,
                        line=block.line,
                        message=f"Filler intro/meta-commentary: '{m.group(0).strip()}'.",
                        excerpt=block.text[:120],
                        suggestion=suggestion,
                        why="Meta-commentary delays the actual technical content.",
                    )
                )

        hedges = _HEDGE_WORDS_RE.findall(block.text)
        if hedges:
            metrics.hedge_words += len(hedges)
            findings.append(
                Finding(
                    rule_id="DS202",
                    dimension=Dimension.EFFICIENCY,
                    severity=Severity.INFO,
                    file_path=file_path,
                    line=block.line,
                    message=f"Unnecessary filler/hedge wording: {', '.join(dict.fromkeys(h.lower() for h in hedges))}.",
                    excerpt=block.text[:120],
                    suggestion="Delete hedge words; state the technical fact plainly.",
                    why="Words like 'basically' and 'obviously' add noise and can alienate unfamiliar readers.",
                )
            )

    if symbols:
        for sym in symbols:
            if _is_redundant_docstring(sym):
                metrics.redundant_docstrings += 1
                findings.append(
                    Finding(
                        rule_id="DS203",
                        dimension=Dimension.EFFICIENCY,
                        severity=Severity.WARNING,
                        file_path=file_path,
                        line=sym.docstring_line or sym.line,
                        message=f"Redundant docstring on `{sym.qualname}` merely restates its name.",
                        excerpt=sym.docstring or "",
                        suggestion="Explain why it exists, its constraints/side effects, or omit if the signature is self-evident.",
                        why="Restating an identifier wastes reading time without adding information.",
                    )
                )

    return metrics, findings


def find_cross_file_duplicates(
    file_blocks: dict[str, list[ProseBlock]],
    min_words: int = 28,
) -> list[Finding]:
    """Detect duplicated paragraphs across different documentation files."""
    seen: dict[str, tuple[str, int, str]] = {}
    findings: list[Finding] = []

    for fpath, blocks in sorted(file_blocks.items()):
        for blk in blocks:
            words = re.findall(r"[a-z0-9]+", blk.text.lower())
            if len(words) < min_words:
                continue
            normalized = " ".join(words)
            digest = hashlib.sha1(normalized.encode("utf-8")).hexdigest()
            if digest in seen:
                orig_file, orig_line, _ = seen[digest]
                if orig_file != fpath:
                    findings.append(
                        Finding(
                            rule_id="DS204",
                            dimension=Dimension.EFFICIENCY,
                            severity=Severity.WARNING,
                            file_path=fpath,
                            line=blk.line,
                            message=(
                                f"Duplicated prose block also appears in {orig_file}:{orig_line}."
                            ),
                            excerpt=blk.text[:120],
                            suggestion=f"Link to {orig_file} instead of duplicating the explanation.",
                            why="Duplicate explanations drift out of sync and increase maintenance cost.",
                        )
                    )
            else:
                seen[digest] = (fpath, blk.line, blk.text[:120])

    return findings
