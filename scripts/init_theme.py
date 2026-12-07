"""Dark-mode toggle for the generated webapp.

Contract with the webapp (kept in sync by hand):
  * the dark theme lives in webapp/src/lib/theme/dark.css;
  * the global stylesheet imports it inside a block delimited by the two marker comment lines below;
  * webapp/src/app.html carries `<meta name="color-scheme" content="light dark" data-theme-meta />`.

Light only (the default) deletes dark.css, the marker block and sets the meta content to "light".
Dark mode keeps everything and only strips the marker lines. Missing files or markers are reported as
warnings, never errors, so the toggle also works on trees that predate the dark theme. Standard library only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

WEBAPP_SRC = Path("webapp/src")
DARK_CSS = WEBAPP_SRC / "lib/theme/dark.css"
APP_HTML = WEBAPP_SRC / "app.html"
START = "/* theme:dark:start */"
END = "/* theme:dark:end */"

_LINE = r"[ \t]*{}[ \t]*\r?\n?"
MARKER_LINE_RE = re.compile(rf"^(?:{_LINE.format(re.escape(START))}|{_LINE.format(re.escape(END))})", re.M)
BLOCK_RE = re.compile(rf"^{_LINE.format(re.escape(START))}.*?^{_LINE.format(re.escape(END))}", re.M | re.S)
META_TAG_RE = re.compile(r"<meta\b[^>]*>")
CONTENT_RE = re.compile(r'(\bcontent=")[^"]*(")')


@dataclass
class ThemeResult:
    changed: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _balanced(text: str) -> bool:
    return text.count(START) == 1 and text.count(END) == 1 and text.index(START) < text.index(END)


def configure_dark_mode(root: Path, dark_mode: bool, dry_run: bool = False) -> ThemeResult:
    """Apply the dark-mode answer to the tree under `root` (see the module docstring)."""
    result = ThemeResult()
    src = root / WEBAPP_SRC
    sheets = sorted(p for p in src.rglob("*.css") if START in _read(p)) if src.is_dir() else []
    if not sheets:
        result.warnings.append(f"dark mode: no stylesheet under {WEBAPP_SRC} has the {START} marker; skipped")

    for sheet in sheets:
        text = _read(sheet)
        rel = str(sheet.relative_to(root))
        if not _balanced(text):
            result.warnings.append(f"dark mode: {rel} must contain exactly one {START} ... {END} block; left untouched")
            continue
        new = MARKER_LINE_RE.sub("", text) if dark_mode else BLOCK_RE.sub("", text)
        _write(sheet, new, text, dry_run, rel, result)

    if not dark_mode:
        css = root / DARK_CSS
        if css.exists():
            result.changed.append(str(DARK_CSS) + " (deleted)")
            if not dry_run:
                css.unlink()
                _prune_empty(css.parent, root / WEBAPP_SRC)
        _set_meta(root / APP_HTML, root, dry_run, result)
    return result


def _set_meta(html: Path, root: Path, dry_run: bool, result: ThemeResult) -> None:
    rel = str(html.relative_to(root))
    if not html.exists():
        result.warnings.append(f"dark mode: {rel} not found; color-scheme meta not changed")
        return
    text = _read(html)
    if not any(_is_theme_meta(tag) for tag in META_TAG_RE.findall(text)):
        result.warnings.append(f'dark mode: no <meta name="color-scheme" ... data-theme-meta> in {rel}; not changed')
        return
    set_light = lambda m: CONTENT_RE.sub(r"\1light\2", m.group(0)) if _is_theme_meta(m.group(0)) else m.group(0)  # noqa: E731
    _write(html, META_TAG_RE.sub(set_light, text), text, dry_run, rel, result)


def _is_theme_meta(tag: str) -> bool:
    """The color-scheme meta the toggle owns: it carries the data-theme-meta attribute (any attribute order)."""
    return 'name="color-scheme"' in tag and re.search(r"\bdata-theme-meta\b", tag) is not None


def _write(path: Path, new: str, old: str, dry_run: bool, rel: str, result: ThemeResult) -> None:
    if new == old:
        return
    result.changed.append(rel)
    if not dry_run:
        with open(path, "w", encoding="utf-8", newline="") as f:  # keep CRLF files CRLF
            f.write(new)


def _read(path: Path) -> str:
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def _prune_empty(directory: Path, stop: Path) -> None:
    """Remove `directory` (and parents up to, not including, `stop`) when the deletion left them empty."""
    while directory != stop and directory.is_dir() and not any(directory.iterdir()):
        directory.rmdir()
        directory = directory.parent
