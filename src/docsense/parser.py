"""Fast parsers for Markdown documentation and Python AST docstrings."""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(slots=True)
class ProseBlock:
    """A contiguous block of human-readable prose with source line number."""

    text: str
    line: int
    kind: str = "paragraph"  # paragraph | docstring | bullet


@dataclass(slots=True)
class MarkdownLink:
    label: str
    target: str
    line: int


@dataclass(slots=True)
class CodeBlock:
    lang: str
    content: str
    line: int


@dataclass(slots=True)
class MarkdownDocument:
    path: str
    raw_text: str
    headings: list[tuple[int, str, str]] = field(default_factory=list)  # (level, text, slug)
    prose_blocks: list[ProseBlock] = field(default_factory=list)
    links: list[MarkdownLink] = field(default_factory=list)
    code_blocks: list[CodeBlock] = field(default_factory=list)
    code_block_count: int = 0
    code_lines: int = 0
    prose_lines: int = 0


@dataclass(slots=True)
class PythonSymbol:
    """A public/internal Python function, method, or class with AST contract info."""

    name: str
    qualname: str
    kind: str  # module | class | function | method
    line: int
    end_line: int
    is_public: bool
    docstring: str | None
    docstring_line: int | None
    params: list[str] = field(default_factory=list)
    has_return_value: bool = False
    return_annotation: str | None = None
    raises: list[str] = field(default_factory=list)
    has_side_effects: bool = False
    complexity: int = 1
    is_route_handler: bool = False
    is_pydantic_model: bool = False
    pydantic_field_count: int = 0
    pydantic_has_field_descriptions: bool = False


@dataclass(slots=True)
class PythonDocument:
    path: str
    raw_text: str
    symbols: list[PythonSymbol] = field(default_factory=list)
    prose_blocks: list[ProseBlock] = field(default_factory=list)
    env_vars: list[tuple[str, int]] = field(default_factory=list)
    code_lines: int = 0
    prose_lines: int = 0
    syntax_error: str | None = None


_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_LINK_RE = re.compile(r"(?<!!)\[([^\]]+)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_INLINE_CODE_RE = re.compile(r"`[^`]+`")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_HTML_ANCHOR_RE = re.compile(r"<a\s+(?:name|id)=[\"']([^\"']+)[\"']\s*>", re.IGNORECASE)
_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]+\)")
_BADGE_LINK_RE = re.compile(r"\[!\[[^\]]*\]\([^)]+\)\]\([^)]+\)")
_EMPTY_LINK_RE = re.compile(r"\[\s*\]\([^)]+\)")
_BARE_URL_RE = re.compile(r"https?://\S+")
_TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
_HR_RE = re.compile(r"^\s*([-*_])\1{2,}\s*$")
_BULLET_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$")
_BLOCKQUOTE_RE = re.compile(r"^\s*>\s?(.*)$")


def github_slug(heading: str) -> str:
    """Approximate GitHub Markdown heading anchor slug generation."""
    # Strip markdown links [text](url) -> text and inline code backticks
    text = _LINK_RE.sub(r"\1", heading)
    text = text.replace("`", "")
    text = text.strip().lower()
    # Keep alphanumeric, spaces, hyphens, underscores; drop punctuation/emojis
    out_chars: list[str] = []
    for ch in text:
        if ch.isalnum() or ch in (" ", "-", "_"):
            out_chars.append(ch)
    slug = "".join(out_chars).strip().replace(" ", "-")
    return slug


def strip_markdown_inline(text: str) -> str:
    """Convert inline Markdown formatting into clean prose for linguistic analysis."""
    # Strip nested badge links [![alt](img)](url) first so URLs don't leak into prose
    text = _BADGE_LINK_RE.sub("", text)
    # Replace standalone images with empty string
    text = _IMAGE_RE.sub("", text)
    # Strip empty-label links [](url)
    text = _EMPTY_LINK_RE.sub("", text)
    # Replace links [label](url) with label
    text = _LINK_RE.sub(r"\1", text)
    # Strip bare URLs so path segments don't look like words/noun compounds
    text = _BARE_URL_RE.sub("", text)
    # Replace inline code with a neutral placeholder token (no underscores, so italic
    # stripping leaves it intact) while preserving sentence grammar.
    text = _INLINE_CODE_RE.sub("CODEREF", text)
    # Remove HTML tags
    text = _HTML_TAG_RE.sub("", text)
    # Strip bold/italic/strikethrough markers
    text = re.sub(r"[*_~]+", "", text)
    return text.strip()


def parse_markdown(path: Path, text: str | None = None) -> MarkdownDocument:
    """Parse a Markdown file into headings, links, code blocks, and prose blocks."""
    raw = text if text is not None else path.read_text(encoding="utf-8", errors="replace")
    doc = MarkdownDocument(path=str(path), raw_text=raw)

    lines = raw.splitlines()
    in_fence = False
    fence_char = ""
    fence_len = 0
    fence_lang = ""
    fence_start = 1
    fence_buf: list[str] = []
    in_html_comment = False
    in_frontmatter = len(lines) > 0 and lines[0].strip() == "---"

    para_lines: list[str] = []
    para_start = 1
    slug_counts: dict[str, int] = {}

    def flush_para() -> None:
        nonlocal para_lines
        if not para_lines:
            return
        joined = " ".join(part.strip() for part in para_lines if part.strip())
        cleaned = strip_markdown_inline(joined)
        if cleaned:
            doc.prose_blocks.append(ProseBlock(text=cleaned, line=para_start, kind="paragraph"))
            doc.prose_lines += len(para_lines)
        para_lines = []

    for idx, line in enumerate(lines, start=1):
        # Skip YAML frontmatter block at start of file
        if in_frontmatter:
            if idx > 1 and line.strip() in ("---", "..."):
                in_frontmatter = False
            continue

        # Track HTML comments
        if in_html_comment:
            if "-->" in line:
                in_html_comment = False
            continue
        if line.lstrip().startswith("<!--"):
            if "-->" not in line:
                in_html_comment = True
            continue

        # Track fenced code blocks
        fence_match = _FENCE_RE.match(line)
        if fence_match:
            marker = fence_match.group(1)
            if not in_fence:
                flush_para()
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
                fence_lang = (
                    line[fence_match.end() :].strip().split()[0].lower()
                    if line[fence_match.end() :].strip()
                    else ""
                )
                fence_start = idx + 1
                fence_buf = []
                doc.code_block_count += 1
            elif marker[0] == fence_char and len(marker) >= fence_len:
                in_fence = False
                doc.code_blocks.append(
                    CodeBlock(lang=fence_lang, content="\n".join(fence_buf), line=fence_start)
                )
                fence_buf = []
            continue

        if in_fence:
            doc.code_lines += 1
            fence_buf.append(line)
            continue

        # Extract explicit HTML anchors (<a name="..."> / <a id="...">), e.g. terraform-docs
        for am in _HTML_ANCHOR_RE.finditer(line):
            doc.headings.append((6, am.group(1), am.group(1).lower()))

        # Extract links on any non-code line (including tables and bullets)
        for m in _LINK_RE.finditer(line):
            doc.links.append(MarkdownLink(label=m.group(1), target=m.group(2), line=idx))

        stripped = line.strip()
        if not stripped or _HR_RE.match(line):
            flush_para()
            continue

        # Headings
        h_match = _HEADING_RE.match(line)
        if h_match:
            flush_para()
            level = len(h_match.group(1))
            heading_text = h_match.group(2).strip()
            base_slug = github_slug(heading_text)
            count = slug_counts.get(base_slug, 0)
            slug_counts[base_slug] = count + 1
            slug = f"{base_slug}-{count}" if count > 0 else base_slug
            doc.headings.append((level, heading_text, slug))
            continue

        # Tables are navigation/reference grids, not prose paragraphs
        if _TABLE_ROW_RE.match(line):
            flush_para()
            continue

        # Unwrap blockquotes
        bq = _BLOCKQUOTE_RE.match(line)
        content = bq.group(1) if bq else line

        # Bullet items are separate short prose units
        bul = _BULLET_RE.match(content)
        if bul:
            flush_para()
            cleaned = strip_markdown_inline(bul.group(1))
            if cleaned:
                doc.prose_blocks.append(ProseBlock(text=cleaned, line=idx, kind="bullet"))
                doc.prose_lines += 1
            continue

        if not para_lines:
            para_start = idx
        para_lines.append(content)

    flush_para()
    return doc


# --- Python AST parser ---

_SIDE_EFFECT_CALLS = frozenset(
    {
        "open",
        "write",
        "write_text",
        "write_bytes",
        "mkdir",
        "unlink",
        "rmdir",
        "rmtree",
        "remove",
        "rename",
        "replace",
        "post",
        "put",
        "patch",
        "delete",
        "request",
        "urlopen",
        "execute",
        "commit",
        "rollback",
        "run",
        "Popen",
        "check_call",
        "check_output",
        "system",
        "send",
        "publish",
        "upload",
        "download",
    }
)


def _cyclomatic_complexity(node: ast.AST) -> int:
    """Compute a lightweight McCabe cyclomatic complexity for a function/method."""
    score = 1
    for child in ast.walk(node):
        if isinstance(
            child,
            (
                ast.If,
                ast.For,
                ast.AsyncFor,
                ast.While,
                ast.ExceptHandler,
                ast.With,
                ast.AsyncWith,
                ast.IfExp,
                ast.Assert,
            ),
        ):
            score += 1
        elif isinstance(child, ast.BoolOp):
            score += max(0, len(child.values) - 1)
        elif isinstance(child, ast.comprehension):
            score += 1 + len(child.ifs)
    return score


def _extract_raises(node: ast.AST) -> list[str]:
    raised: list[str] = []
    for child in ast.walk(node):
        if isinstance(child, ast.Raise) and child.exc is not None:
            exc = child.exc
            if isinstance(exc, ast.Call):
                exc = exc.func
            if isinstance(exc, ast.Name):
                raised.append(exc.id)
            elif isinstance(exc, ast.Attribute):
                raised.append(exc.attr)
    # Deduplicate preserving order
    return list(dict.fromkeys(raised))


def _has_return_value(node: ast.AST) -> bool:
    for child in ast.walk(node):
        if (
            isinstance(child, ast.Return)
            and child.value is not None
            and not (isinstance(child.value, ast.Constant) and child.value.value is None)
        ):
            return True
        if isinstance(child, (ast.Yield, ast.YieldFrom)):
            return True
    return False


def _has_side_effects(node: ast.AST) -> bool:
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            func = child.func
            name = (
                func.id
                if isinstance(func, ast.Name)
                else (func.attr if isinstance(func, ast.Attribute) else "")
            )
            if name in _SIDE_EFFECT_CALLS:
                return True
    return False


def _docstring_line(node: ast.AST) -> int | None:
    body = getattr(node, "body", None)
    if not body:
        return None
    first = body[0]
    if (
        isinstance(first, ast.Expr)
        and isinstance(first.value, ast.Constant)
        and isinstance(first.value.value, str)
    ):
        return first.lineno
    return None


def _clean_docstring_prose(docstring: str) -> str:
    """Strip reST/Google/NumPy directive headers and code blocks from docstrings."""
    lines: list[str] = []
    in_doctest = False
    for raw_line in docstring.splitlines():
        stripped = raw_line.strip()
        if stripped.startswith(">>>") or stripped.startswith("..."):
            in_doctest = True
            continue
        if in_doctest and not stripped:
            in_doctest = False
            continue
        if in_doctest:
            continue
        if stripped.startswith("```"):
            continue
        # Skip pure section headers like "Args:", "Returns:", "Raises:"
        if re.match(
            r"^(Args|Arguments|Parameters|Returns|Yields|Raises|Example|Examples|Notes?):?$",
            stripped,
        ):
            continue
        if re.match(r"^[-=]{3,}$", stripped):
            continue
        lines.append(stripped)
    return "\n".join(lines).strip()


_ROUTE_DECORATORS = frozenset(
    {"get", "post", "put", "patch", "delete", "route", "api_route", "websocket"}
)


def _is_route_handler(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for dec in node.decorator_list:
        func = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(func, ast.Attribute) and func.attr in _ROUTE_DECORATORS:
            return True
    return False


def _pydantic_info(node: ast.ClassDef) -> tuple[bool, int, bool]:
    """Return (is_pydantic_model, field_count, has_field_descriptions)."""
    bases = set()
    for b in node.bases:
        if isinstance(b, ast.Name):
            bases.add(b.id)
        elif isinstance(b, ast.Attribute):
            bases.add(b.attr)
    if not (bases & {"BaseModel", "BaseSettings"}):
        return False, 0, False
    field_count = 0
    has_desc = False
    for stmt in node.body:
        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            if not stmt.target.id.startswith("_"):
                field_count += 1
            if isinstance(stmt.value, ast.Call):
                for kw in stmt.value.keywords:
                    if kw.arg == "description":
                        has_desc = True
    return True, field_count, has_desc


def _extract_env_vars(tree: ast.AST) -> list[tuple[str, int]]:
    """Extract environment variable names read via os.environ / os.getenv."""
    found: dict[str, int] = {}
    for node in ast.walk(tree):
        # os.getenv("FOO") / os.environ.get("FOO")
        if isinstance(node, ast.Call) and node.args:
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                func = node.func
                if isinstance(func, ast.Attribute) and func.attr in ("getenv", "get"):
                    is_env = (
                        func.attr == "getenv"
                        or (isinstance(func.value, ast.Attribute) and func.value.attr == "environ")
                        or (isinstance(func.value, ast.Name) and func.value.id == "environ")
                    )
                    if is_env and re.match(r"^[A-Z][A-Z0-9_]{2,}$", first.value):
                        found.setdefault(first.value, node.lineno)
        # os.environ["FOO"]
        elif isinstance(node, ast.Subscript):
            val = node.value
            is_env = (isinstance(val, ast.Attribute) and val.attr == "environ") or (
                isinstance(val, ast.Name) and val.id == "environ"
            )
            slc = node.slice
            if (
                is_env
                and isinstance(slc, ast.Constant)
                and isinstance(slc.value, str)
                and re.match(r"^[A-Z][A-Z0-9_]{2,}$", slc.value)
            ):
                found.setdefault(slc.value, node.lineno)
    return list(found.items())


def parse_python(path: Path, text: str | None = None) -> PythonDocument:
    """Parse a Python file's AST to extract docstrings and contract metadata."""
    raw = text if text is not None else path.read_text(encoding="utf-8", errors="replace")
    doc = PythonDocument(path=str(path), raw_text=raw, code_lines=len(raw.splitlines()))

    try:
        tree = ast.parse(raw, filename=str(path))
    except SyntaxError as exc:
        doc.syntax_error = str(exc)
        return doc

    doc.env_vars = _extract_env_vars(tree)

    # Module docstring
    mod_doc = ast.get_docstring(tree, clean=True)
    if mod_doc:
        dline = _docstring_line(tree) or 1
        doc.symbols.append(
            PythonSymbol(
                name=path.stem,
                qualname=path.stem,
                kind="module",
                line=1,
                end_line=len(raw.splitlines()),
                is_public=not path.stem.startswith("_"),
                docstring=mod_doc,
                docstring_line=dline,
            )
        )
        cleaned = _clean_docstring_prose(mod_doc)
        if cleaned:
            doc.prose_blocks.append(ProseBlock(text=cleaned, line=dline, kind="docstring"))
            doc.prose_lines += len(mod_doc.splitlines())

    def visit_body(body: list[ast.stmt], parent_qual: str = "", in_class: bool = False) -> None:
        for node in body:
            if isinstance(node, ast.ClassDef):
                qual = f"{parent_qual}.{node.name}" if parent_qual else node.name
                is_pub = not node.name.startswith("_")
                ds = ast.get_docstring(node, clean=True)
                dline = _docstring_line(node)
                is_pyd, pyd_fields, pyd_desc = _pydantic_info(node)
                doc.symbols.append(
                    PythonSymbol(
                        name=node.name,
                        qualname=qual,
                        kind="class",
                        line=node.lineno,
                        end_line=node.end_lineno or node.lineno,
                        is_public=is_pub,
                        docstring=ds,
                        docstring_line=dline,
                        complexity=max(1, len(node.body)),
                        is_pydantic_model=is_pyd,
                        pydantic_field_count=pyd_fields,
                        pydantic_has_field_descriptions=pyd_desc,
                    )
                )
                if ds:
                    cleaned = _clean_docstring_prose(ds)
                    if cleaned:
                        doc.prose_blocks.append(
                            ProseBlock(text=cleaned, line=dline or node.lineno, kind="docstring")
                        )
                        doc.prose_lines += len(ds.splitlines())
                visit_body(node.body, parent_qual=qual, in_class=True)

            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qual = f"{parent_qual}.{node.name}" if parent_qual else node.name
                is_dunder = node.name.startswith("__") and node.name.endswith("__")
                is_pub = not node.name.startswith("_")
                if in_class and is_dunder:
                    is_pub = False

                args = node.args
                all_args = [
                    *(a.arg for a in args.posonlyargs),
                    *(a.arg for a in args.args),
                    *(a.arg for a in args.kwonlyargs),
                ]
                if in_class and all_args and all_args[0] in ("self", "cls"):
                    all_args = all_args[1:]

                ret_ann = ast.unparse(node.returns) if node.returns is not None else None
                ds = ast.get_docstring(node, clean=True)
                dline = _docstring_line(node)

                doc.symbols.append(
                    PythonSymbol(
                        name=node.name,
                        qualname=qual,
                        kind="method" if in_class else "function",
                        line=node.lineno,
                        end_line=node.end_lineno or node.lineno,
                        is_public=is_pub,
                        docstring=ds,
                        docstring_line=dline,
                        params=all_args,
                        has_return_value=_has_return_value(node),
                        return_annotation=ret_ann,
                        raises=_extract_raises(node),
                        has_side_effects=_has_side_effects(node),
                        complexity=_cyclomatic_complexity(node),
                        is_route_handler=_is_route_handler(node),
                    )
                )
                if ds:
                    cleaned = _clean_docstring_prose(ds)
                    if cleaned:
                        doc.prose_blocks.append(
                            ProseBlock(text=cleaned, line=dline or node.lineno, kind="docstring")
                        )
                        doc.prose_lines += len(ds.splitlines())

    visit_body(tree.body)
    return doc
