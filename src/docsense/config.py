"""Configuration loading for DocSense."""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # pragma: no cover
    tomllib = None  # type: ignore[assignment]


@dataclass(slots=True)
class DocSenseConfig:
    weights: dict[str, float] = field(
        default_factory=lambda: {
            "readability": 30.0,
            "efficiency": 20.0,
            "usefulness": 30.0,
            "maintainability": 20.0,
        }
    )
    fail_under: float = 70.0
    max_sentence_words: int = 32
    ideal_avg_sentence_words: int = 18
    max_paragraph_words: int = 110
    max_noun_stack: int = 3
    max_clause_depth: int = 3
    max_parentheticals_per_sentence: int = 1
    min_complexity_for_docstring: int = 4
    min_params_for_doc: int = 3
    ignore: list[str] = field(
        default_factory=lambda: [
            ".git",
            ".venv",
            "venv",
            "env",
            ".pytest_cache",
            ".mypy_cache",
            ".ruff_cache",
            "__pycache__",
            "node_modules",
            "dist",
            "build",
            ".tox",
            ".nox",
            "site-packages",
            "worktrees",
            "results",
            ".terraform",
            "*.egg-info",
        ]
    )
    include_extensions: list[str] = field(default_factory=lambda: [".md", ".py"])
    allow_vocabulary: set[str] = field(default_factory=set)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> DocSenseConfig:
        cfg = cls()
        if "weights" in raw and isinstance(raw["weights"], dict):
            for k, v in raw["weights"].items():
                if k in cfg.weights:
                    cfg.weights[k] = float(v)
        thresholds = raw.get("thresholds", {})
        if isinstance(thresholds, dict):
            for attr in (
                "fail_under",
                "max_sentence_words",
                "ideal_avg_sentence_words",
                "max_paragraph_words",
                "max_noun_stack",
                "max_clause_depth",
                "max_parentheticals_per_sentence",
                "min_complexity_for_docstring",
                "min_params_for_doc",
            ):
                if attr in thresholds:
                    val = thresholds[attr]
                    setattr(cfg, attr, float(val) if attr == "fail_under" else int(val))
        if "ignore" in raw and isinstance(raw["ignore"], list):
            cfg.ignore = [str(x) for x in raw["ignore"]]
        if "include_extensions" in raw and isinstance(raw["include_extensions"], list):
            cfg.include_extensions = [str(x).lower() for x in raw["include_extensions"]]
        if "allow_vocabulary" in raw and isinstance(raw["allow_vocabulary"], list):
            cfg.allow_vocabulary = {str(x).lower() for x in raw["allow_vocabulary"]}
        return cfg


def load_default_yaml_text() -> str:
    """Return the bundled default.yml content (works in wheels and editable checkouts)."""
    bundled = resources.files("docsense").joinpath("data", "default.yml")
    if bundled.is_file():
        return bundled.read_text(encoding="utf-8")
    # Editable checkout fallback: <repo>/rules/default.yml
    repo_fallback = Path(__file__).resolve().parents[2] / "rules" / "default.yml"
    if repo_fallback.is_file():
        return repo_fallback.read_text(encoding="utf-8")
    raise FileNotFoundError("Could not locate default.yml in package data or rules/.")


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k] = _deep_merge(merged[k], v)
        else:
            merged[k] = v
    return merged


def load_config(root: Path, config_path: Path | None = None) -> DocSenseConfig:
    """Load default config merged with .docsense.yml or pyproject.toml [tool.docsense]."""
    base_data: dict[str, Any] = yaml.safe_load(load_default_yaml_text()) or {}

    if config_path is not None and config_path.is_file():
        user_data = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        return DocSenseConfig.from_dict(_deep_merge(base_data, user_data))

    search_dir = root if root.is_dir() else root.parent
    for candidate in (".docsense.yml", ".docsense.yaml", "docsense.yml"):
        p = search_dir / candidate
        if p.is_file():
            user_data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            return DocSenseConfig.from_dict(_deep_merge(base_data, user_data))

    pyproject = search_dir / "pyproject.toml"
    if pyproject.is_file() and tomllib is not None:
        try:
            data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
            tool_cfg = data.get("tool", {}).get("docsense")
            if isinstance(tool_cfg, dict):
                return DocSenseConfig.from_dict(_deep_merge(base_data, tool_cfg))
        except Exception:
            pass

    return DocSenseConfig.from_dict(base_data)
