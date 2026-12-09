"""Safe, meaning-preserving documentation fixer (`docsense fix`).

Applies only unambiguous, low-risk plain-English rewrites outside fenced code
blocks and inline code spans, shows a unified diff, and reports before/after
DocSense scores.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from pathlib import Path

from docsense.analyzer import scan_path

_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_INLINE_CODE_SPLIT_RE = re.compile(r"(`[^`]+`)")


def _preserve_case(original: str, replacement: str) -> str:
    if original.isupper():
        return replacement.upper()
    if original[:1].isupper():
        return replacement[:1].upper() + replacement[1:]
    return replacement


_SAFE_REWRITES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\butilizes\b", re.IGNORECASE), "uses"),
    (re.compile(r"\butilize\b", re.IGNORECASE), "use"),
    (re.compile(r"\butilizing\b", re.IGNORECASE), "using"),
    (re.compile(r"\bleverages\b", re.IGNORECASE), "uses"),
    (re.compile(r"\bleverage\b", re.IGNORECASE), "use"),
    (re.compile(r"\bleveraging\b", re.IGNORECASE), "using"),
    (re.compile(r"\bin\s+order\s+to\b", re.IGNORECASE), "to"),
    (re.compile(r"\bserves\s+as\s+(a|an|the)\b", re.IGNORECASE), r"is \1"),
    (re.compile(r"\bserve\s+as\s+(a|an|the)\b", re.IGNORECASE), r"be \1"),
    (re.compile(r"\bdelves\s+into\b", re.IGNORECASE), "covers"),
    (re.compile(r"\bdelve\s+into\b", re.IGNORECASE), "cover"),
    (re.compile(r"\bseamlessly\s+", re.IGNORECASE), ""),
    (re.compile(r"\bplease\s+note\s+that\s+", re.IGNORECASE), ""),
    (re.compile(r"\bit\s+is\s+worth\s+noting\s+that\s+", re.IGNORECASE), ""),
]


@dataclass(slots=True)
class FixResult:
    file_path: str
    replacements: int
    before_score: float
    after_score: float
    diff_text: str
    new_content: str


def _rewrite_prose_segment(segment: str) -> tuple[str, int]:
    count = 0
    out = segment
    for pat, repl in _SAFE_REWRITES:

        def _sub(m: re.Match[str], r: str = repl) -> str:
            nonlocal count
            count += 1
            expanded = m.expand(r)
            if not expanded:
                return ""
            return _preserve_case(m.group(0), expanded)

        out = pat.sub(_sub, out)
    # Collapse accidental double spaces introduced by removals
    out = re.sub(r"  +", " ", out)
    return out, count


def fix_markdown_text(raw: str) -> tuple[str, int]:
    """Apply safe rewrites to Markdown prose while leaving code blocks and inline code intact."""
    lines = raw.splitlines(keepends=True)
    out_lines: list[str] = []
    in_fence = False
    fence_char = ""
    fence_len = 0
    total_changes = 0

    for line in lines:
        fm = _FENCE_RE.match(line)
        if fm:
            marker = fm.group(1)
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len:
                in_fence = False
            out_lines.append(line)
            continue

        if in_fence:
            out_lines.append(line)
            continue

        # Preserve inline code spans `...`
        parts = _INLINE_CODE_SPLIT_RE.split(line)
        rebuilt: list[str] = []
        for idx, part in enumerate(parts):
            if idx % 2 == 1:
                rebuilt.append(part)
            else:
                new_part, n = _rewrite_prose_segment(part)
                total_changes += n
                rebuilt.append(new_part)
        out_lines.append("".join(rebuilt))

    return "".join(out_lines), total_changes


def fix_file(path: Path, write: bool = False) -> FixResult:
    """Preview or apply safe plain-English fixes to a file and measure score delta."""
    original = path.read_text(encoding="utf-8", errors="replace")
    before_rep = scan_path(path)
    new_text, changes = fix_markdown_text(original)

    diff = "".join(
        difflib.unified_diff(
            original.splitlines(keepends=True),
            new_text.splitlines(keepends=True),
            fromfile=f"a/{path.name}",
            tofile=f"b/{path.name}",
        )
    )

    if changes == 0:
        return FixResult(
            file_path=str(path),
            replacements=0,
            before_score=before_rep.scores.total,
            after_score=before_rep.scores.total,
            diff_text="",
            new_content=original,
        )

    if write:
        path.write_text(new_text, encoding="utf-8")
        after_rep = scan_path(path)
    else:
        # Measure after_score without mutating the target file
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            tmp_file = Path(tmp) / path.name
            tmp_file.write_text(new_text, encoding="utf-8")
            after_rep = scan_path(tmp_file)

    return FixResult(
        file_path=str(path),
        replacements=changes,
        before_score=before_rep.scores.total,
        after_score=after_rep.scores.total,
        diff_text=diff,
        new_content=new_text,
    )
