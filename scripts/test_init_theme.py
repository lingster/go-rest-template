"""Tests for the dark-mode toggle, run against fixture files (the webapp's theme files may not exist yet).

    uv run python -m unittest discover -s scripts -v
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import init_theme as theme  # noqa: E402

LAYOUT_CSS = """\
@import 'tailwindcss';
@plugin '@tailwindcss/forms';

/* theme:dark:start */
@import '../lib/theme/dark.css';
/* theme:dark:end */

.brand { color: teal; }
"""
APP_HTML = """\
<!doctype html>
<html>
	<head>
		<meta name="color-scheme" content="light dark" data-theme-meta />
		<meta charset="utf-8" />
	</head>
</html>
"""


def build(root: Path, css=LAYOUT_CSS, html=APP_HTML, dark_css=True) -> None:
    (root / "webapp/src/routes").mkdir(parents=True)
    (root / "webapp/src/lib/theme").mkdir(parents=True)
    if css is not None:
        (root / "webapp/src/routes/layout.css").write_text(css)
    if html is not None:
        (root / "webapp/src/app.html").write_text(html)
    if dark_css:
        (root / "webapp/src/lib/theme/dark.css").write_text(":root { color-scheme: dark; }\n")


class DarkModeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def css(self) -> str:
        return (self.root / "webapp/src/routes/layout.css").read_text()

    def html(self) -> str:
        return (self.root / "webapp/src/app.html").read_text()

    def test_light_only_removes_module_block_and_meta(self):
        build(self.root)
        result = theme.configure_dark_mode(self.root, dark_mode=False)
        self.assertEqual(result.warnings, [])
        self.assertFalse((self.root / "webapp/src/lib/theme/dark.css").exists())
        self.assertFalse((self.root / "webapp/src/lib/theme").exists(), "empty theme folder is pruned")
        self.assertEqual(self.css(), "@import 'tailwindcss';\n@plugin '@tailwindcss/forms';\n\n\n.brand { color: teal; }\n")
        self.assertNotIn("dark.css", self.css())
        self.assertNotIn("theme:dark", self.css())
        self.assertIn('<meta name="color-scheme" content="light" data-theme-meta />', self.html())
        self.assertEqual(len(result.changed), 3)

    def test_dark_mode_keeps_module_and_strips_only_the_marker_lines(self):
        build(self.root)
        result = theme.configure_dark_mode(self.root, dark_mode=True)
        self.assertEqual(result.warnings, [])
        self.assertTrue((self.root / "webapp/src/lib/theme/dark.css").exists())
        self.assertEqual(self.css(), LAYOUT_CSS.replace("/* theme:dark:start */\n", "").replace("/* theme:dark:end */\n", ""))
        self.assertIn("@import '../lib/theme/dark.css';", self.css())
        self.assertEqual(self.html(), APP_HTML, "dark mode leaves app.html alone")
        self.assertEqual(result.changed, ["webapp/src/routes/layout.css"])

    def test_finds_the_stylesheet_by_marker_wherever_it_lives(self):
        build(self.root, css=None)
        other = self.root / "webapp/src/lib/styles/global.css"
        other.parent.mkdir(parents=True)
        other.write_text(LAYOUT_CSS)
        theme.configure_dark_mode(self.root, dark_mode=False)
        self.assertNotIn("dark.css", other.read_text())

    def test_dry_run_changes_nothing(self):
        build(self.root)
        result = theme.configure_dark_mode(self.root, dark_mode=False, dry_run=True)
        self.assertEqual(len(result.changed), 3)
        self.assertEqual(self.css(), LAYOUT_CSS)
        self.assertEqual(self.html(), APP_HTML)
        self.assertTrue((self.root / "webapp/src/lib/theme/dark.css").exists())

    def test_missing_markers_warn_and_skip(self):
        build(self.root, css="@import 'tailwindcss';\n")
        for dark in (True, False):
            result = theme.configure_dark_mode(self.root, dark_mode=dark)
            self.assertTrue(any("marker" in w for w in result.warnings), result.warnings)
            self.assertEqual(self.css(), "@import 'tailwindcss';\n")

    def test_light_only_still_cleans_meta_and_file_when_markers_are_missing(self):
        build(self.root, css="@import 'tailwindcss';\n")
        result = theme.configure_dark_mode(self.root, dark_mode=False)
        self.assertEqual(len(result.warnings), 1)
        self.assertIn('content="light"', self.html())
        self.assertFalse((self.root / "webapp/src/lib/theme/dark.css").exists())

    def test_tree_without_any_theme_files_only_warns(self):
        (self.root / "webapp/src").mkdir(parents=True)
        for dark in (True, False):
            result = theme.configure_dark_mode(self.root, dark_mode=dark)
            self.assertEqual(result.changed, [])
            self.assertTrue(result.warnings)
        self.assertEqual(theme.configure_dark_mode(self.root / "nowhere", dark_mode=False).changed, [])

    def test_missing_meta_tag_warns(self):
        build(self.root, html="<html><head></head></html>")
        result = theme.configure_dark_mode(self.root, dark_mode=False)
        self.assertTrue(any("color-scheme" in w for w in result.warnings))
        self.assertEqual(self.html(), "<html><head></head></html>")

    def test_unbalanced_markers_are_left_untouched(self):
        broken = "/* theme:dark:start */\n@import '../lib/theme/dark.css';\n"
        build(self.root, css=broken)
        result = theme.configure_dark_mode(self.root, dark_mode=False)
        self.assertEqual(self.css(), broken)
        self.assertTrue(any("exactly one" in w for w in result.warnings))

    def test_indented_markers_and_crlf(self):
        css = "a{}\r\n  /* theme:dark:start */\r\n  @import 'x';\r\n  /* theme:dark:end */\r\nb{}\r\n"
        build(self.root, css=css)
        theme.configure_dark_mode(self.root, dark_mode=False)
        self.assertEqual((self.root / "webapp/src/routes/layout.css").read_bytes(), b"a{}\r\nb{}\r\n")

    def test_meta_attribute_order_does_not_matter(self):
        build(self.root, html='<meta data-theme-meta content="light dark" name="color-scheme">')
        theme.configure_dark_mode(self.root, dark_mode=False)
        self.assertEqual(self.html(), '<meta data-theme-meta content="light dark" name="color-scheme">'.replace("light dark", "light"))


if __name__ == "__main__":
    unittest.main()
