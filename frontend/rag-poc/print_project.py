#!/usr/bin/env python3
"""
Minimal-token project summariser for LLM-driven workflows.

What changed vs. original:
- Removed 'public' from default skip_dirs so the PWA assets are scanned.
- Added include_* controls to force-include important files (manifest.json, manifest.webmanifest).
- Added CLI flags: --include-dirs, --include-files, --include-exts.
- Clearer logging and docstrings, and worker count tied to number of files.

Examples:
    python print_project.py --root backend --out backend_summary.txt --log-level INFO
    python print_project.py \
        --root path/to/project \
        --out project_summary.txt \
        --log-level INFO \
        --skip-dirs tests docs \
        --skip-exts md rst \
        --include-files manifest.json manifest.webmanifest \
        --max-bytes 1048576 \
        --gzip
"""
from __future__ import annotations

import argparse
import gzip
import logging
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, List, Set

# ──────────────────────────────────────────────────────────────
# Logging
# ──────────────────────────────────────────────────────────────
LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(message)s"
logging.basicConfig(format=LOG_FORMAT, level=logging.WARNING)
logger = logging.getLogger("print_project")

# ──────────────────────────────────────────────────────────────
# Dataclass Config
# ──────────────────────────────────────────────────────────────
@dataclass(slots=True)
class SummaryConfig:
    """
    Configuration for project summarization.

    Notes:
    - 'skip_*' sets are for broad exclusions (speed/size).
    - 'include_*' sets hard-override skips for critical items (e.g., manifest.json).
    """

    root: Path
    out_path: Path

    log_level: str = "WARNING"

    # Directories to skip entirely (relative names anywhere in the tree).
    # 'public' was removed so we include PWA assets by default.
    skip_dirs: Set[str] = field(
        default_factory=lambda: {
            # tooling / caches / VCS
            ".git", ".hg", ".svn", ".idea", ".vscode", ".ruff_cache", "logs", "assets", "coverage", ".nyc_output",
            ".mypy_cache", ".pytest_cache", ".tox", ".coverage", ".cargo", "storybook-static", "__snapshots__",
            # runtime artefacts / virtualenvs
            ".venv", "venv", "__pycache__", "node_modules", "dist", "build", ".next",
            "target", "inline_js", "inline_css", "static", "css", "cooler_jazzmin", "inlines",
            # CI artefacts
            ".github", ".circleci", ".gitlab", ".azure-pipelines",
            # docs / site build
            "_build", "docs", "documentation", "coverage_html", "test-results", "playwright-report", "tests"
        }
    )

    # File extensions to skip (lowercased dot-prefixed).
    skip_exts: Set[str] = field(
        default_factory=lambda: {
            # binaries / archives
            ".db", ".pkl", ".pickle", ".sqlite", ".parquet", ".txt", ".gitignore", ".test.js", ".test.ts", ".spec.js",
            ".zip", ".tar", ".tar.gz", ".tgz", ".bz2", ".xz", ".7z", ".db-journal",
            ".dll", ".so", ".dylib", ".bin", ".map", ".mdx",
            # media / large assets
            ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico",
            ".mp4", ".mov", ".mkv", ".mp3", ".wav", ".flac", ".ogg",
            # office / pdf
            ".pdf", ".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx",
            # compiled python
            ".pyc", ".pyo", ".pyd",
            # data too verbose for context
            ".csv", ".tsv", ".log",
            # dependency / lock files
            ".lock", ".log.html",
            # editor swap
            ".swp", ".swo", ".tmp", "common_issues", ".md", ".txt"
        }
    )

    # Filenames to skip (exact match, case-sensitive)
    skip_filenames: Set[str] = field(
        default_factory=lambda: {
            "README", "README.md", "CHANGELOG", "LICENSE", "COPYING",
            "yarn.lock",
            "package-lock.json", "pnpm-lock.yaml", "Pipfile.lock",
            "poetry.lock", "seed_backend.py", ".gitignore", "print.css",
        }
    )

    # NEW: hard include controls (override skips for critical items)
    include_dirs: Set[str] = field(default_factory=set)  # e.g., {"public"}
    include_exts: Set[str] = field(default_factory=set)
    include_filenames: Set[str] = field(
        default_factory=lambda: {"manifest.json", "manifest.webmanifest"}
    )

    # Size cap
    max_bytes: int = 2_000_000  # skip files bigger than 2 MB

    # Output
    gzip_output: bool = False


# ──────────────────────────────────────────────────────────────
# Minifiers
# ──────────────────────────────────────────────────────────────
RE_MULTI_WS = re.compile(r"\s+")
RE_TRIPLE_QUOTE = re.compile(r'("""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\')', re.DOTALL)
RE_HTML_COMMENT = re.compile(r"<!--[\s\S]*?-->", re.DOTALL)
RE_CSS_COMMENT = re.compile(r"/\*[\s\S]*?\*/", re.DOTALL)


def minify_python(src: str) -> str:
    """Remove docstrings and comments while preserving code logic."""
    src = RE_TRIPLE_QUOTE.sub("", src)
    out: List[str] = []
    for line in src.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        newline, i = "", 0
        in_sq = in_dq = False
        while i < len(line):
            ch, nxt = line[i], line[i + 1 : i + 2]
            if ch == "'" and not in_dq:
                in_sq = not in_sq
            elif ch == '"' and not in_sq:
                in_dq = not in_dq
            elif ch == "#" and not in_sq and not in_dq:
                break
            newline += ch
            i += 1
        if newline.strip():
            out.append(newline.rstrip())
    return "\n".join(out)


def minify_html(src: str) -> str:
    """Strip comments and collapse whitespace for HTML-like content."""
    src = RE_HTML_COMMENT.sub("", src)
    src = re.sub(r">\s+<", "><", src)
    return RE_MULTI_WS.sub(" ", src).strip()


def minify_css(src: str) -> str:
    """Remove comments and unnecessary whitespace in CSS."""
    src = RE_CSS_COMMENT.sub("", src)
    src = RE_MULTI_WS.sub(" ", src)
    return re.sub(r"\s*([{}:;,])\s*", r"\1", src).strip()


def _minify_js_like(src: str) -> str:
    """Heuristic minifier for JS/TS/JSX/TSX: strips comments & compresses ws."""
    out, i, n = [], 0, len(src)
    in_sq = in_dq = in_bt = in_sc = in_mc = False
    while i < n:
        ch, nxt = src[i], src[i + 1 : i + 2]
        # comments
        if not (in_sq or in_dq or in_bt):
            if not in_sc and not in_mc and ch == "/" and nxt == "/":
                in_sc, i = True, i + 2
                continue
            if not in_sc and not in_mc and ch == "/" and nxt == "*":
                in_mc, i = True, i + 2
                continue
            if in_sc and ch == "\n":
                in_sc = False
            if in_mc and ch == "*" and nxt == "/":
                in_mc, i = False, i + 2
                continue
            if in_sc or in_mc:
                i += 1
                continue
        # strings / template literals
        if ch == "'" and not (in_dq or in_bt):
            in_sq = not in_sq
        elif ch == '"' and not (in_sq or in_bt):
            in_dq = not in_dq
        elif ch == "`" and not (in_sq or in_dq):
            in_bt = not in_bt
        out.append(ch)
        i += 1
    joined = "".join(out)
    joined = RE_MULTI_WS.sub(" ", joined)
    return re.sub(r"\s*([{}();,:<>+\-*/=&|^%!])\s*", r"\1", joined).strip()


MINIFIERS: dict[str, Callable[[str], str]] = {
    ".py": minify_python,
    ".html": minify_html,
    ".htm": minify_html,
    ".jinja": minify_html,
    ".djhtml": minify_html,
    ".css": minify_css,
    ".scss": minify_css,
    ".js": _minify_js_like,
    ".jsx": _minify_js_like,
    ".ts": _minify_js_like,
    ".tsx": _minify_js_like,
}


def minify_generic(src: str) -> str:
    """Fallback minifier: trim lines & collapse whitespace."""
    return " ".join(ln.strip() for ln in src.splitlines() if ln.strip())


def minify(path: Path, text: str) -> str:
    """Dispatch to type-specific minifier based on file extension."""
    return MINIFIERS.get(path.suffix.lower(), minify_generic)(text)


# ──────────────────────────────────────────────────────────────
# Core helpers
# ──────────────────────────────────────────────────────────────
def should_skip(path: Path, cfg: SummaryConfig) -> bool:
    """
    Determine whether to skip a file based on config.

    Precedence:
      1) If matches include_filenames / include_exts / include_dirs -> do NOT skip
      2) Else apply skip_dirs / skip_filenames / skip_exts
      3) Enforce size cap last
    """
    suffix = path.suffix.lower()
    # 1) Hard include checks
    if (
        path.name in cfg.include_filenames
        or suffix in cfg.include_exts
        or any(part in cfg.include_dirs for part in path.parts)
    ):
        # Still allow size guard to prevent giant blobs
        try:
            return path.stat().st_size > cfg.max_bytes
        except OSError:
            return True

    # 2) Broad skips
    if any(part in cfg.skip_dirs for part in path.parts):
        return True
    if path.name in cfg.skip_filenames:
        return True
    if suffix in cfg.skip_exts:
        return True

    # 3) Size guard
    try:
        return path.stat().st_size > cfg.max_bytes
    except OSError:
        return True


def iter_files(root: Path, cfg: SummaryConfig) -> List[Path]:
    """
    Walk the tree and collect candidate files honoring skips & includes.
    Returns a list so we can size the ThreadPool appropriately.
    """
    collected: List[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        # Keep dirs unless in skip_dirs (include_dirs are always kept)
        dirnames[:] = [
            d for d in dirnames
            if (d not in cfg.skip_dirs) or (d in cfg.include_dirs)
        ]
        for fname in filenames:
            relative = Path(dirpath) / fname
            relative = relative.relative_to(root)
            full = root / relative
            if full.is_file() and not should_skip(full, cfg):
                collected.append(relative)
    return collected


def build_tree(root: Path, cfg: SummaryConfig) -> List[str]:
    """Render a directory tree showing included files only."""
    lines: List[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            d for d in dirnames
            if (d not in cfg.skip_dirs) or (d in cfg.include_dirs)
        ]
        depth = len(Path(dirpath).relative_to(root).parts)
        indent = " " * (depth * 4)
        dirname = Path(dirpath).name if dirpath != str(root) else "."
        # Only show the directory if it or any children will be included
        show_dir = any(
            not should_skip(Path(dirpath) / f, cfg) for f in filenames
        ) or dirnames
        if show_dir:
            lines.append(f"{indent}{dirname}/")
        for fname in sorted(filenames):
            fp = Path(dirpath) / fname
            if not should_skip(fp, cfg):
                lines.append(f"{indent}    {fname}")
    return lines


def read_and_minify(root: Path, rel_fp: Path, cfg: SummaryConfig) -> str | None:
    """Read a file as UTF-8 and minify based on its type. Return None on failure."""
    full = root / rel_fp
    try:
        text = full.read_text(encoding="utf-8")
    except (UnicodeDecodeError, PermissionError, OSError) as exc:
        logger.debug("Unreadable file %s: %s", rel_fp, exc)
        return None
    try:
        return minify(rel_fp, text)
    except Exception as exc:
        logger.warning("Minifier error for %s: %s", rel_fp, exc)
        return None


def generate_summary(cfg: SummaryConfig) -> str:
    """Produce the directory tree plus minified contents of included files."""
    start_time = time.perf_counter()

    logger.info("[1/3] Building directory tree …")
    tree_lines = build_tree(cfg.root, cfg)
    lines: List[str] = ["=== DIRECTORY TREE ===", *tree_lines]

    logger.info("[2/3] Scanning candidate files …")
    paths = iter_files(cfg.root, cfg)
    if not paths:
        logger.warning("No files matched the criteria under %s", cfg.root)

    # Tie worker count to number of paths (bounded)
    max_workers = min(32, max(1, len(paths)))
    logger.info("Using %d worker(s) for %d file(s)", max_workers, len(paths))

    logger.info("[3/3] Reading and minifying …")
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        future_to_path = {pool.submit(read_and_minify, cfg.root, p, cfg): p for p in paths}
        for fut in as_completed(future_to_path):
            rel_fp = future_to_path[fut]
            minified = fut.result()
            if minified:
                lines.append(f"\n--- PATH:{rel_fp} ---")
                lines.append(minified)

    elapsed = time.perf_counter() - start_time
    logger.info("Finished summary in %.2fs", elapsed)
    return "\n".join(lines) + "\n"


def write_summary(text: str, cfg: SummaryConfig) -> None:
    """Write the summary to a file (optionally gzipped)."""
    if cfg.gzip_output:
        out_path = cfg.out_path.with_suffix(cfg.out_path.suffix + ".gz")
        with gzip.open(out_path, "wt", encoding="utf-8") as fh:
            fh.write(text)
    else:
        out_path = cfg.out_path
        out_path.write_text(text, encoding="utf-8")
    logger.info("Summary written to %s (%.1f kB)", out_path, len(text) / 1024)


# ──────────────────────────────────────────────────────────────
# CLI
# ──────────────────────────────────────────────────────────────
def parse_args(argv: list[str]) -> SummaryConfig:
    """Parse CLI args into a SummaryConfig object."""
    parser = argparse.ArgumentParser(description="Generate token-minimal project summary.")
    parser.add_argument("--root", default=".", help="Project root directory (default: .)")
    parser.add_argument("--subdir", default=None, help="Optional subdirectory under root to summarize")
    parser.add_argument("--out", default=None, help="Output file (default: <root>_summary.txt)")
    parser.add_argument("--log-level", default="WARNING", help="Logging level (DEBUG, INFO …)")

    # Skip controls
    parser.add_argument("--skip-dirs", nargs="*", default=[], help="Extra dirs to skip")
    parser.add_argument("--skip-exts", nargs="*", default=[], help="Extra extensions to skip")

    # Include controls (override skips)
    parser.add_argument("--include-dirs", nargs="*", default=[], help="Dirs to force-include (override skip_dirs)")
    parser.add_argument("--include-exts", nargs="*", default=[], help="Extensions to force-include (e.g. json)")
    parser.add_argument("--include-files", nargs="*", default=[], help="Filenames to force-include (exact name)")

    parser.add_argument("--max-bytes", type=int, default=2_000_000, help="Skip files larger than N bytes (default: 2 MB)")
    parser.add_argument("--gzip", action="store_true", help="Gzip the output file")

    args = parser.parse_args(argv)

    # Resolve base root
    root = Path(args.root).resolve()

    # Apply subdirectory if provided
    if args.subdir:
        root = root / args.subdir

    if not root.exists():
        parser.error(f"Target directory {root} does not exist")

    out_path = Path(args.out) if args.out else Path(f"{root.name}_summary.txt")

    cfg = SummaryConfig(root=root, out_path=out_path, gzip_output=args.gzip)

    # Logging level
    cfg.log_level = args.log_level.upper()
    logging.getLogger().setLevel(cfg.log_level)

    # Apply user skip options
    cfg.skip_dirs |= set(args.skip_dirs)
    cfg.skip_exts |= {e.lower() if e.startswith(".") else f".{e.lower()}" for e in args.skip_exts}

    # Apply user include options (override)
    cfg.include_dirs |= set(args.include_dirs)
    cfg.include_exts |= {e.lower() if e.startswith(".") else f".{e.lower()}" for e in args.include_exts}
    cfg.include_filenames |= set(args.include_files)

    # Ensure 'public' is included by default (if user didn't explicitly skip it)
    # We removed it from skip_dirs, but allow the user to force-include via CLI too.
    cfg.max_bytes = args.max_bytes

    return cfg


def main(argv: list[str] | None = None) -> None:
    """Entry point."""
    cfg = parse_args(argv or sys.argv[1:])
    summary = generate_summary(cfg)
    write_summary(summary, cfg)


if __name__ == "__main__":
    main()
