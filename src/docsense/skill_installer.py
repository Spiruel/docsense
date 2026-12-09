"""Install, locate, or export the bundled agent-agnostic DocSense SKILL.md."""

from __future__ import annotations

import os
import sys
from importlib import resources
from pathlib import Path

AGENT_TARGETS: dict[str, Path] = {
    "agents": Path.home() / ".agents" / "skills" / "docsense" / "SKILL.md",
    "claude": Path.home() / ".claude" / "skills" / "docsense" / "SKILL.md",
    "codex": Path.home() / ".codex" / "skills" / "docsense" / "SKILL.md",
    "cursor": Path.cwd() / ".cursor" / "rules" / "docsense.mdc",
}

_HINT_MARKER = Path.home() / ".cache" / "docsense" / "skill_hint_shown"


def resolve_skill_source_path() -> Path:
    """Return the filesystem path of the bundled SKILL.md (wheel or editable checkout)."""
    bundled = resources.files("docsense").joinpath("data", "SKILL.md")
    if bundled.is_file():
        return Path(str(bundled))
    repo_fallback = Path(__file__).resolve().parents[2] / "SKILL.md"
    if repo_fallback.is_file():
        return repo_fallback
    raise FileNotFoundError("Could not locate bundled SKILL.md.")


def load_skill_text() -> str:
    """Return the bundled agent-agnostic SKILL.md content."""
    bundled = resources.files("docsense").joinpath("data", "SKILL.md")
    if bundled.is_file():
        return bundled.read_text(encoding="utf-8")
    return resolve_skill_source_path().read_text(encoding="utf-8")


def is_skill_installed() -> bool:
    """Check whether DocSense's SKILL.md is already installed for any standard agent."""
    return any(
        p.exists()
        for p in (
            AGENT_TARGETS["agents"],
            AGENT_TARGETS["claude"],
            AGENT_TARGETS["codex"],
            Path.cwd() / ".agents" / "skills" / "docsense" / "SKILL.md",
            Path.cwd() / ".claude" / "skills" / "docsense" / "SKILL.md",
        )
    )


def maybe_skill_install_hint() -> str | None:
    """Return a one-time interactive TTY hint if no agent skill is installed yet."""
    if os.environ.get("CI") or os.environ.get("DOCSENSE_NO_HINT"):
        return None
    if not sys.stdout.isatty():
        return None
    if is_skill_installed() or _HINT_MARKER.exists():
        return None
    try:
        _HINT_MARKER.parent.mkdir(parents=True, exist_ok=True)
        _HINT_MARKER.write_text("1\n", encoding="utf-8")
    except OSError:
        pass
    return (
        "Tip: Install the bundled agent-agnostic skill with "
        "`docsense skill install` (works with Antigravity, Claude Code, Codex, Cursor)."
    )


def install_skill(
    target: str = "agents",
    dest: Path | None = None,
    project: bool = False,
    force: bool = False,
) -> list[Path]:
    """Install the DocSense skill for one or all AI coding agents."""
    content = load_skill_text()

    if dest is not None:
        out_paths = [dest / "SKILL.md" if dest.is_dir() or dest.suffix == "" else dest]
    elif project:
        out_paths = [Path.cwd() / ".agents" / "skills" / "docsense" / "SKILL.md"]
    elif target == "all":
        out_paths = [AGENT_TARGETS["agents"], AGENT_TARGETS["claude"], AGENT_TARGETS["codex"]]
    elif target in AGENT_TARGETS:
        out_paths = [AGENT_TARGETS[target]]
    else:
        raise ValueError(f"Unknown target '{target}'. Choose from: all, {', '.join(AGENT_TARGETS)}")

    written: list[Path] = []
    for out_path in out_paths:
        if out_path.exists() and not force:
            raise FileExistsError(f"{out_path} already exists (pass --force to overwrite).")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(content, encoding="utf-8")
        written.append(out_path)
    return written
