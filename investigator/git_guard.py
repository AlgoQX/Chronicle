"""Conservative local Git metadata gate for trusted synthetic snapshots.

Never use an imported gitdir pointer, alternate store, lazy/promisor object
retrieval, arbitrary Git configuration, or external program. This is defense
in depth, not parsing isolation for adversarial Git object bytes. Require an
immutable, independently reviewed repository fixture.
"""
import re
from pathlib import Path
import os
import stat


class GitSourceError(ValueError):
    pass


def _refuse():
    raise GitSourceError("unsupported imported Git metadata")


def verify_repo(repo: Path) -> None:
    root = repo / ".git"
    if not root.is_dir() or root.is_symlink():
        _refuse()
    for parent in [repo, root]:
        if parent.is_symlink() or not stat.S_ISDIR(parent.lstat().st_mode):
            _refuse()
    def walk_error(exc):
        _refuse()
    for current, dirs, files in os.walk(root, followlinks=False, onerror=walk_error):
        for n in dirs + files:
            candidate = Path(current) / n
            mode = candidate.lstat().st_mode
            if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
                _refuse()
            rel = candidate.relative_to(root).as_posix()
            if rel in {"commondir", "gitdir", "config.worktree", "worktrees", "shallow",
                       "objects/info/alternates", "objects/info/http-alternates", "info/grafts"} or rel.endswith(".promisor"):
                _refuse()
    cfg_file = root / "config"
    if not cfg_file.is_file() or cfg_file.stat().st_size > 65_536:
        _refuse()
    # Parse a deliberately narrow, unquoted subset of git config syntax.
    # A generic INI parser may interpret indented Git keys as continuations;
    # accepting arbitrary includes/escapes/continuations would not be safe.
    cfg = {}
    section = None
    try:
        for line in cfg_file.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            head = re.fullmatch(r"\[(core|user)\]", line.strip())
            if head:
                section = head[1]
                if section in cfg:
                    _refuse()
                cfg[section] = {}
                continue
            entry = re.fullmatch(r'[ \t]+([a-zA-Z]+)[ \t]*=[ \t]*([^\\"#;\x00-\x1f]*)', line)
            if not entry or section is None:
                _refuse()
            key, value = entry[1].lower(), entry[2].strip()
            if key in cfg[section]:
                _refuse()
            cfg[section][key] = value
    except (OSError, UnicodeError):
        _refuse()
    if "core" not in cfg:
        _refuse()
    core = cfg["core"]
    safe_bools = {"filemode", "logallrefupdates", "ignorecase", "precomposeunicode", "symlinks"}
    if set(core) - safe_bools - {"repositoryformatversion", "bare"}:
        _refuse()
    if core.get("repositoryformatversion") != "0" or core.get("bare") != "false":
        _refuse()
    if any(core[key] not in ("true", "false") for key in safe_bools if key in core):
        _refuse()
    if "user" in cfg and set(cfg["user"]) - {"name", "email"}:
        _refuse()
