"""Tests for init_project.py: run it on a copy of the repo and check the result.

    uv run python -m unittest discover -s scripts -v     # or: uv run --with pytest pytest scripts
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import init_project as ip  # noqa: E402
from test_init_stripe import CLAIM, CLAIMABLE_PROFILE, LOGGED_IN_PROFILE, PK, SK, WH, FakeRunner, fake_cli  # noqa: E402
from test_init_theme import APP_HTML, LAYOUT_CSS  # noqa: E402
from test_init_wizard import Script  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
OLD_NAMES = ("go-rest-template", "Go REST Template", "SaaS Starter", "saas_app", "saasApp", "saas-webapp", "com.example")


def copy_repo(dst: Path) -> Path:
    files = subprocess.run(["git", "ls-files", "-z"], cwd=REPO, capture_output=True, check=True).stdout
    for rel in filter(None, files.decode().split("\0")):
        src = REPO / rel
        if src.is_file():
            (dst / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst / rel)
    return dst


class NamingTests(unittest.TestCase):
    def test_defaults_for_leading_digit(self):
        self.assertEqual(ip.slugify("6-Pack App"), "6-pack-app")
        self.assertEqual(ip.default_dart_package("6-pack-app"), "six_pack_app")
        self.assertEqual(ip.default_bundle_id("lingster", "6-pack-app"), "com.lingster.sixpackapp")
        self.assertEqual(ip.default_worker("6-pack-app"), "six-pack-app")

    def test_validation_rejects_bad_values(self):
        s = ip.Settings("X", "Bad Slug", "o", "github.com/o/x/backend", "9pkg", "com.9x.app", "w", "a", "not-an-email")
        msgs = " ".join(s.validate())
        for flag in ("--slug", "--dart-package", "--bundle-id", "--email"):
            self.assertIn(flag, msgs)


class GoogleHelperTests(unittest.TestCase):
    def test_reversed_client_id(self):
        self.assertEqual(ip.reversed_client_id("1234-abc.apps.googleusercontent.com"), "com.googleusercontent.apps.1234-abc")


class LandingHelperTests(unittest.TestCase):
    def test_origins(self):
        self.assertEqual(ip.site_origin("https://www.acme.test/path"), "https://www.acme.test")
        self.assertEqual(ip.webapp_origin("https://www.acme.test/"), "https://app.acme.test")
        self.assertEqual(ip.webapp_origin("https://acme.test"), "https://app.acme.test")

    def test_title_fits_search_results(self):
        self.assertEqual(ip.landing_title("Acme", "Fast"), "Acme \u2013 Fast")
        self.assertEqual(ip.landing_title("Acme", "x" * 80), "Acme")

    def test_ts_string_quoting(self):
        self.assertEqual(ip.ts_string("plain"), "'plain'")
        self.assertEqual(ip.ts_string("it's"), '"it\'s"')

    def test_validation_rejects_bad_landing_values(self):
        s = ip.Settings("X", "x", "o", "github.com/o/x/backend", "x", "com.o.x", "x", "a", "a@b.co",
                        tagline="two\nlines", site_url="http://insecure.test")
        msgs = " ".join(s.validate())
        self.assertIn("--tagline", msgs)
        self.assertIn("--site-url", msgs)


class InitProjectTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = copy_repo(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def run_init(self, *extra):
        argv = ["--yes", "--skip-docs", "--name", "6-Pack App", "--owner", "acme", "--author", "Acme Ltd",
                "--email", "dev@acme.test", *extra]
        return ip.main(argv, root=self.root, ask=lambda *_: "", out=lambda *_: None)

    def test_renames_everything(self):
        self.assertEqual(self.run_init(), 0)
        leftovers = [
            f"{p.relative_to(self.root)}: {name}"
            for p, text in ip.text_files(self.root)
            for name in OLD_NAMES
            if name in text
        ]
        self.assertEqual(leftovers, [])
        self.assertIn("module github.com/acme/6-pack-app/backend", (self.root / "backend/go.mod").read_text())
        self.assertIn("name: six_pack_app", (self.root / "flutter_app/pubspec.yaml").read_text())
        self.assertIn('"six-pack-app"', (self.root / "webapp/wrangler.jsonc").read_text())
        self.assertIn("Acme Ltd", (self.root / "LICENSE").read_text())
        # The name under the app icon (and the in-app name) is the display name, not the package name.
        self.assertIn("appName = '6-Pack App'", (self.root / "flutter_app/lib/core/config/app_config.dart").read_text())
        self.assertIn("<string>6-Pack App</string>", (self.root / "flutter_app/ios/Runner/Info.plist").read_text())
        self.assertIn('android:label="6-Pack App"', (self.root / "flutter_app/android/app/src/main/AndroidManifest.xml").read_text())
        activity = self.root / ip.KOTLIN_DIR / "com/acme/sixpackapp/MainActivity.kt"
        self.assertIn("package com.acme.sixpackapp", activity.read_text())
        self.assertFalse((self.root / ip.KOTLIN_DIR / "com/example").exists())
        self.assertFalse((self.root / "scripts").exists())
        self.assertFalse((self.root / "copier.yml").exists())
        self.assertFalse((self.root / ".github/workflows/template.yml").exists())
        readme = (self.root / "README.md").read_text()
        self.assertNotIn("template-only", readme)
        self.assertNotIn("## Using this template", readme)
        self.assertIn("## Before deploying", readme)

    def test_refuses_to_run_twice(self):
        self.assertEqual(self.run_init("--keep-generator"), 0)
        self.assertEqual(self.run_init(), 1)

    def test_dry_run_writes_nothing(self):
        before = (self.root / "backend/go.mod").read_text()
        self.assertEqual(self.run_init("--dry-run"), 0)
        self.assertEqual((self.root / "backend/go.mod").read_text(), before)

    def test_google_stays_disabled_by_default(self):
        self.assertEqual(self.run_init(), 0)
        self.assertRegex((self.root / "backend/.env.example").read_text(), r"(?m)^GOOGLE_CLIENT_IDS=$")
        self.assertIn("PUBLIC_GOOGLE_SIGNIN=false", (self.root / "webapp/.env.example").read_text())

    def test_google_client_ids_prefill_examples(self):
        web, ios = "111-web.apps.googleusercontent.com", "222-ios.apps.googleusercontent.com"
        self.assertEqual(self.run_init("--google-web-client-id", web, "--google-ios-client-id", ios), 0)
        self.assertRegex((self.root / "backend/.env.example").read_text(), rf"(?m)^GOOGLE_CLIENT_IDS={web},{ios}$")
        self.assertIn("PUBLIC_GOOGLE_SIGNIN=true", (self.root / "webapp/.env.example").read_text())
        cfg = (self.root / "flutter_app/config/app.example.json").read_text()
        self.assertIn(f'"GOOGLE_SERVER_CLIENT_ID": "{web}"', cfg)
        self.assertIn(f'"GOOGLE_IOS_CLIENT_ID": "{ios}"', cfg)
        xc = (self.root / "flutter_app/ios/Flutter/Google.xcconfig").read_text()
        self.assertRegex(xc, rf"(?m)^GOOGLE_IOS_CLIENT_ID = {ios}$")
        self.assertRegex(xc, r"(?m)^GOOGLE_REVERSED_CLIENT_ID = com\.googleusercontent\.apps\.222-ios$")
        self.assertRegex(xc, rf"(?m)^GOOGLE_SERVER_CLIENT_ID = {web}$")

    def test_invalid_google_client_id_is_rejected(self):
        self.assertEqual(self.run_init("--google-web-client-id", "not-a-client-id"), 2)

    # --- landing page ---
    def landing(self):
        return json.loads((self.root / "backend/conf/landing.json").read_text())

    def test_landing_defaults_from_name(self):
        self.assertEqual(self.run_init(), 0)
        data = self.landing()
        self.assertEqual(data["siteName"], "6-Pack App")
        self.assertEqual(data["tagline"], ip.DEFAULT_TAGLINE)
        self.assertEqual(data["url"], "https://example.com/")
        self.assertEqual(data["publisher"]["name"], "Acme Ltd")
        self.assertEqual(data["publisher"]["email"], "dev@acme.test")
        self.assertRegex(data["lastModified"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertIn("com.acme.sixpackapp", data["stores"]["playStoreUrl"])

    def test_landing_and_webapp_use_tagline_and_site_url(self):
        self.assertEqual(self.run_init("--tagline", "Lift smarter, not harder", "--site-url", "https://www.acme.test/"), 0)
        data = self.landing()
        self.assertEqual(data["url"], "https://www.acme.test/")
        self.assertEqual(data["title"], "6-Pack App \u2013 Lift smarter, not harder")
        self.assertEqual(data["hero"]["headline"], "Lift smarter, not harder")
        self.assertEqual(data["publisher"]["url"], "https://www.acme.test")
        self.assertEqual(data["footer"]["links"][0]["href"], "https://app.acme.test")
        seo = (self.root / "webapp/src/lib/seo.ts").read_text()
        self.assertIn("export const SITE_NAME = '6-Pack App';", seo)
        self.assertIn("export const TAGLINE = 'Lift smarter, not harder';", seo)
        self.assertIn("export const WEB_ORIGIN = 'https://app.acme.test';", seo)
        self.assertIn("export const MAIN_SITE_URL = 'https://www.acme.test/';", seo)
        robots = (self.root / "webapp/static/robots.txt").read_text()
        self.assertIn("Sitemap: https://app.acme.test/sitemap.xml", robots)

    def test_tagline_with_apostrophe_is_a_valid_ts_string(self):
        self.assertEqual(self.run_init(), 0)
        self.assertIn('export const TAGLINE = "Your app\'s one-line pitch";', (self.root / "webapp/src/lib/seo.ts").read_text())

    def test_invalid_site_url_is_rejected(self):
        self.assertEqual(self.run_init("--site-url", "http://insecure.test"), 2)

    @unittest.skipUnless(shutil.which("go"), "go not installed")
    def test_backend_landing_tests_pass_after_rename(self):
        self.assertEqual(self.run_init("--tagline", "Lift smarter", "--site-url", "https://acme.test"), 0)
        result = subprocess.run(["go", "test", ".", "./landing"], cwd=self.root / "backend", capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
    # --- /landing page ---
    # --- store release ---
    def test_store_files_are_renamed(self):
        self.assertEqual(self.run_init(), 0)
        read = lambda rel: (self.root / rel).read_text()  # noqa: E731
        config = read("tool/fastlane/app_config.rb")
        self.assertIn('ANDROID_PACKAGE = "com.acme.sixpackapp"', config)
        self.assertIn('IOS_BUNDLE_ID = "com.acme.sixpackapp"', config)
        self.assertIn('KEYCHAIN_NAME = "6-pack-app-ci"', config)
        self.assertIn('DEFAULT_APPLE_TEAM_ID = ""', config)
        for rel in ("flutter_app/android/fastlane/metadata/android/en-US/title.txt",
                    "flutter_app/ios/fastlane/metadata/en-GB/name.txt",
                    "flutter_app/ios/fastlane/metadata/en-US/name.txt"):
            self.assertEqual(read(rel), "6-Pack App")
        self.assertIn("6-Pack App", read("flutter_app/android/fastlane/metadata/android/en-US/short_description.txt"))
        self.assertIn("package:six_pack_app/", read("flutter_app/test_store/support/store_harness.dart"))
        self.assertIn("2026 Acme Ltd", read("flutter_app/ios/fastlane/metadata/copyright.txt"))
        self.assertIn("APP_KEYSTORE_PATH", read("flutter_app/android/app/build.gradle.kts"))
        self.assertIn("storeAppName = '6-Pack App'", read("flutter_app/test_store/store_shots.dart"))

    def test_apple_team_id_is_baked_in_only_when_given(self):
        self.assertEqual(self.run_init("--apple-team-id", "ABCDE12345"), 0)
        self.assertIn('DEFAULT_APPLE_TEAM_ID = "ABCDE12345"', (self.root / ip.APP_CONFIG).read_text())

    def test_invalid_apple_team_id_is_rejected(self):
        self.assertEqual(self.run_init("--apple-team-id", "abc"), 2)

    def test_long_app_name_warns(self):
        s = ip.Settings("N" * 31, "n", "o", "github.com/o/n/backend", "n", "com.o.n", "n", "a", "a@b.co")
        self.assertEqual(len(ip.store_warnings(s)), 1)
        s.name = "Short"
        self.assertEqual(ip.store_warnings(s), [])
    # --- end store release ---

    @unittest.skipUnless(shutil.which("go"), "go not installed")
    def test_backend_still_builds(self):
        self.assertEqual(self.run_init(), 0)
        result = subprocess.run(["go", "build", "./..."], cwd=self.root / "backend", capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


class FlowTests(unittest.TestCase):
    """The whole script on a copy of the repo: wizard, summary, dark-mode and Stripe options, exit codes."""

    BASE = ("--skip-docs", "--name", "Demo Shop", "--owner", "acme", "--author", "Acme Ltd", "--email", "dev@acme.test")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = copy_repo(Path(self.tmp.name))
        self.addCleanup(self.tmp.cleanup)
        self.out: list[str] = []

    def add_theme_fixtures(self):
        """The webapp theme files come from another branch; stand them in so the toggle has something to edit."""
        src = self.root / "webapp/src"
        (src / "lib/theme").mkdir(parents=True, exist_ok=True)
        (src / "lib/theme/dark.css").write_text(":root { color-scheme: dark; }\n")
        (src / "routes/layout.css").write_text(LAYOUT_CSS)
        (src / "app.html").write_text(APP_HTML)

    def run_main(self, *argv, script=None, cli=None):
        script = script or Script()
        code = ip.main(list(argv), root=self.root, ask=script.ask, ask_secret=script.ask_secret,
                       out=self.out.append, cli=cli or fake_cli(FakeRunner()))
        return code

    @property
    def transcript(self) -> str:
        return "\n".join(self.out)

    def go_mod(self) -> str:
        return (self.root / "backend/go.mod").read_text()

    def css(self) -> str:
        return (self.root / "webapp/src/routes/layout.css").read_text()

    # --- non-interactive mode ---
    def test_the_documented_command_runs_without_prompts(self):
        self.add_theme_fixtures()
        code = self.run_main("--name", "6-Pack App", "--owner", "lingster", "--yes", "--dark-mode", "no", "--stripe", "none", "--skip-docs",
                             script=Script())  # Script() raises if anything is asked
        self.assertEqual(code, 0, self.transcript)
        self.assertIn("module github.com/lingster/6-pack-app/backend", self.go_mod())

    def test_non_interactive_alias_and_missing_required_values(self):
        before = self.go_mod()
        self.assertEqual(self.run_main("--non-interactive", "--skip-docs", "--owner", "acme"), 2)
        self.assertIn("Missing required values for non-interactive mode: --name", self.transcript)
        self.assertEqual(self.go_mod(), before)
        self.assertEqual(self.run_main("--non-interactive", "--skip-docs", "--name", "X"), 2)

    def test_non_interactive_reports_invalid_values_clearly(self):
        self.assertEqual(self.run_main("--yes", *self.BASE, "--slug", "Bad Slug", "--stripe", "keys"), 2)
        self.assertIn("--slug 'Bad Slug' is invalid", self.transcript)
        self.assertIn("stripe secret key is required", self.transcript)

    # --- dry run ---
    def test_dry_run_prints_the_plan_and_changes_nothing(self):
        self.add_theme_fixtures()
        runner = FakeRunner(CLAIMABLE_PROFILE)
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file() and ".git" not in p.parts}
        code = self.run_main("--yes", "--dry-run", *self.BASE, "--dark-mode", "no", "--stripe", "sandbox", "--stripe-email", "me@acme.test",
                             cli=fake_cli(runner))
        self.assertEqual(code, 0, self.transcript)
        after = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file() and ".git" not in p.parts}
        self.assertEqual(before, after)
        self.assertEqual(runner.created(), [], "dry run must not create a sandbox")
        self.assertFalse((self.root / ".env").exists())
        for expected in ("Summary", "Demo Shop", "light only", "stripe --non-interactive sandboxes create".replace("--non-interactive sandboxes create", "sandboxes create"),
                         "Dry run: nothing was changed"):
            self.assertIn(expected, self.transcript)

    def test_dry_run_warns_when_the_stripe_cli_is_missing(self):
        self.assertEqual(self.run_main("--yes", "--dry-run", *self.BASE, "--stripe", "sandbox", "--stripe-email", "a@b.co",
                                       cli=fake_cli(FakeRunner(), installed=False)), 0)
        self.assertIn("NOT installed", self.transcript)

    # --- dark mode ---
    def test_light_only_by_default(self):
        self.add_theme_fixtures()
        self.assertEqual(self.run_main("--yes", *self.BASE), 0, self.transcript)
        self.assertFalse((self.root / "webapp/src/lib/theme/dark.css").exists())
        self.assertNotIn("dark.css", self.css())
        self.assertNotIn("theme:dark", self.css())
        self.assertIn('content="light"', (self.root / "webapp/src/app.html").read_text())

    def test_dark_mode_yes_keeps_the_module_and_strips_markers(self):
        self.add_theme_fixtures()
        self.assertEqual(self.run_main("--yes", *self.BASE, "--dark-mode", "yes"), 0, self.transcript)
        self.assertTrue((self.root / "webapp/src/lib/theme/dark.css").exists())
        self.assertIn("@import '../lib/theme/dark.css';", self.css())
        self.assertNotIn("theme:dark", self.css())
        self.assertIn('content="light dark"', (self.root / "webapp/src/app.html").read_text())

    def _strip_theme_module(self):
        """Simulate a project without the opt-in dark module (no dark.css, no marker block)."""
        (self.root / "webapp/src/lib/theme/dark.css").unlink(missing_ok=True)
        for css in (self.root / "webapp/src").rglob("*.css"):
            text = css.read_text()
            if "theme:dark:start" in text:
                css.write_text(re.sub(r"/\* theme:dark:start \*/.*?/\* theme:dark:end \*/\n?", "", text, flags=re.S))

    def test_dark_mode_without_theme_files_warns_but_succeeds(self):
        self._strip_theme_module()
        self.assertEqual(self.run_main("--yes", *self.BASE, "--dark-mode", "no"), 0, self.transcript)
        self.assertIn("Warning: dark mode", self.transcript)

    def test_light_only_removes_shipped_dark_module(self):
        dark = self.root / "webapp/src/lib/theme/dark.css"
        if not dark.exists():
            self.skipTest("template copy has no dark module")
        self.assertEqual(self.run_main("--yes", *self.BASE, "--dark-mode", "no"), 0, self.transcript)
        self.assertFalse(dark.exists())
        for css in (self.root / "webapp/src").rglob("*.css"):
            self.assertNotIn("theme:dark", css.read_text(), css)
        self.assertRegex((self.root / "webapp/src/app.html").read_text(), r'content="light"[^>]*data-theme-meta|data-theme-meta[^>]*content="light"')

    # --- stripe ---
    def test_stripe_none_writes_no_env_file(self):
        runner = FakeRunner()
        self.assertEqual(self.run_main("--yes", *self.BASE, "--stripe", "none", cli=fake_cli(runner)), 0)
        self.assertFalse((self.root / ".env").exists())
        self.assertEqual(runner.calls, [], "the Stripe CLI is not touched when billing is off")
        self.assertIn("billing is off", self.transcript)

    def test_stripe_keys_from_flags_are_written_masked_and_private(self):
        code = self.run_main("--yes", *self.BASE, "--stripe", "keys", "--stripe-secret-key", SK, "--stripe-publishable-key", PK,
                             "--stripe-webhook-secret", WH)
        self.assertEqual(code, 0, self.transcript)
        env = (self.root / ".env").read_text()
        self.assertRegex(env, rf"(?m)^STRIPE_SECRET_KEY={SK}$")
        self.assertRegex(env, rf"(?m)^STRIPE_PUBLISHABLE_KEY={PK}$")
        self.assertRegex(env, rf"(?m)^STRIPE_WEBHOOK_SECRET={WH}$")
        self.assertIn("POSTGRES_USER=app", env, ".env starts from .env.example")
        self.assertEqual((self.root / ".env").stat().st_mode & 0o777, 0o600)
        for secret in (SK, PK, WH):
            self.assertNotIn(secret, self.transcript)
        self.assertIn("sk_test_…abcd", self.transcript)

    def test_stripe_keys_typed_at_a_hidden_prompt(self):
        # tagline, site url, slug, author, email, derive names (default), google n, dark n, menu "keys", apple team, confirm
        script = Script(["", "", "", "", "", "", "n", "n", "keys", "", "y"], secrets=[SK, "", ""])
        code = self.run_main("--skip-docs", "--name", "Demo Shop", "--owner", "acme", script=script)
        self.assertEqual(code, 0, self.transcript)
        self.assertRegex((self.root / ".env").read_text(), rf"(?m)^STRIPE_SECRET_KEY={SK}$")
        self.assertNotIn(SK, self.transcript + "".join(label for label, _ in script.prompts))

    def test_stripe_keys_from_the_environment(self):
        import os
        old = os.environ.get("STRIPE_SECRET_KEY")
        os.environ["STRIPE_SECRET_KEY"] = SK
        self.addCleanup(lambda: os.environ.pop("STRIPE_SECRET_KEY") if old is None else os.environ.__setitem__("STRIPE_SECRET_KEY", old))
        self.assertEqual(self.run_main("--yes", *self.BASE, "--stripe", "keys"), 0, self.transcript)
        self.assertRegex((self.root / ".env").read_text(), rf"(?m)^STRIPE_SECRET_KEY={SK}$")

    def test_stripe_sandbox_claimable(self):
        runner = FakeRunner(profile="", create_stdout="ok", profile_after_create=CLAIMABLE_PROFILE)
        code = self.run_main("--yes", *self.BASE, "--stripe", "sandbox", "--stripe-email", "me@acme.test", cli=fake_cli(runner))
        self.assertEqual(code, 0, self.transcript)
        self.assertEqual(runner.created(), [["/fake/bin/stripe", "sandboxes", "create", "--non-interactive", "--email", "me@acme.test"]])
        env = (self.root / ".env").read_text()
        self.assertRegex(env, r"(?m)^STRIPE_SECRET_KEY=rkcs_test_\w+$")
        self.assertIn(CLAIM, self.transcript)
        self.assertIn("2026-12-13", self.transcript)
        self.assertIn("CLAIM THE SANDBOX", self.transcript)
        self.assertIn("charges_enabled=false", self.transcript)
        self.assertNotIn("rkcs_test_FAKE", self.transcript, "keys are never printed unmasked")
        self.assertIn("stripe listen", self.transcript)

    def test_stripe_sandbox_managed_when_logged_in(self):
        runner = FakeRunner(LOGGED_IN_PROFILE, create_stdout=f'{{"id":"acct_9","secret_key":"{SK}","publishable_key":"{PK}"}}')
        self.assertEqual(self.run_main("--yes", *self.BASE, "--stripe", "sandbox", cli=fake_cli(runner)), 0, self.transcript)
        self.assertEqual(runner.created(), [["/fake/bin/stripe", "sandboxes", "create", "--non-interactive", "Demo Shop"]])
        self.assertRegex((self.root / ".env").read_text(), rf"(?m)^STRIPE_PUBLISHABLE_KEY={PK}$")
        self.assertNotIn("CLAIM THE SANDBOX", self.transcript)

    def test_stripe_sandbox_failure_changes_nothing(self):
        before = self.go_mod()
        runner = FakeRunner(CLAIMABLE_PROFILE, create_rc=1, create_stderr="network down")
        code = self.run_main("--yes", *self.BASE, "--stripe", "sandbox", "--stripe-email", "a@b.co", cli=fake_cli(runner))
        self.assertEqual(code, ip.EXIT_STRIPE)
        self.assertEqual(self.go_mod(), before)
        self.assertFalse((self.root / ".env").exists())
        self.assertIn("network down", self.transcript)
        self.assertTrue((self.root / "scripts/init_project.py").exists(), "the generator stays so the run can be retried")

    def test_existing_env_value_is_kept(self):
        (self.root / ".env").write_text("STRIPE_SECRET_KEY=sk_test_" "EXISTING0123456789\n")
        self.assertEqual(self.run_main("--yes", *self.BASE, "--stripe", "keys", "--stripe-secret-key", SK), 0)
        self.assertIn("sk_test_" "EXISTING0123456789", (self.root / ".env").read_text())
        self.assertIn("kept the existing", self.transcript)

    def test_live_keys_are_refused(self):
        self.assertEqual(self.run_main("--yes", *self.BASE, "--stripe", "keys", "--stripe-secret-key", "sk_live_" "FAKEabcdefgh1234"), 2)
        self.assertIn("live keys are refused", self.transcript)
        self.assertNotIn("sk_live_" "FAKEabcdefgh1234", self.transcript)

    # --- interactive session ---
    def test_interactive_session_end_to_end(self):
        self.add_theme_fixtures()
        script = Script(
            ["Demo Shop", "Sell more", "https://demo.test", "acme", "", "Acme Ltd", "dev@acme.test",
             "y", "n", "yes", "none", "",  # derive names, no google, dark mode yes, stripe none, no apple team
             "y"])  # confirm
        self.assertEqual(self.run_main("--skip-docs", script=script), 0, self.transcript)
        self.assertIn("Step 1/7: Project", self.transcript)
        self.assertIn("Summary: this is what will change", self.transcript)
        self.assertIn("Apply these changes? [Y/n]", script.labels())
        self.assertIn("module github.com/acme/demo-shop/backend", self.go_mod())
        self.assertTrue((self.root / "webapp/src/lib/theme/dark.css").exists())
        self.assertFalse((self.root / "scripts").exists())

    def test_declining_the_summary_changes_nothing(self):
        before = self.go_mod()
        script = Script(["Demo", "", "", "acme", "", "", "", "y", "n", "n", "none", "", "n"])
        self.assertEqual(self.run_main("--skip-docs", script=script), ip.EXIT_ABORTED)
        self.assertEqual(self.go_mod(), before)
        self.assertIn("Aborted: nothing was changed", self.transcript)
        self.assertTrue((self.root / "scripts").exists())

    def test_ctrl_c_exits_cleanly_without_modifying_anything(self):
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file() and ".git" not in p.parts}

        def interrupt(*_):
            raise KeyboardInterrupt

        code = ip.main(["--skip-docs"], root=self.root, ask=interrupt, out=self.out.append, cli=fake_cli(FakeRunner()))
        self.assertEqual(code, ip.EXIT_INTERRUPTED)
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file() and ".git" not in p.parts})
        self.assertIn("nothing was changed", self.transcript)

    def test_ctrl_c_at_the_confirmation_prompt(self):
        answers = iter(["Demo", "", "", "acme", "", "", "", "y", "n", "n", "none", ""])

        def ask(label, default):
            try:
                return next(answers)
            except StopIteration:
                raise KeyboardInterrupt from None

        before = self.go_mod()
        self.assertEqual(ip.main(["--skip-docs"], root=self.root, ask=ask, out=self.out.append, cli=fake_cli(FakeRunner())), 130)
        self.assertEqual(self.go_mod(), before)

    def test_closed_stdin_aborts_with_a_hint(self):
        def eof(*_):
            raise EOFError

        code = ip.main(["--skip-docs"], root=self.root, ask=eof, out=self.out.append, cli=fake_cli(FakeRunner()))
        self.assertEqual(code, 130)
        self.assertIn("--yes", self.transcript)

    # --- copier ---
    def test_copier_task_passes_the_new_answers_as_flags(self):
        text = (REPO / "copier.yml").read_text()
        for flag in ("--dark-mode", "--stripe", "--stripe-email"):
            self.assertIn(f"- {flag}\n", text)
        for question in ("dark_mode:", "stripe:", "stripe_email:"):
            self.assertIn(f"\n{question}\n", text)
        self.assertNotIn("--stripe-secret-key", text, "copier echoes task arguments, so secrets must come from the environment")


if __name__ == "__main__":
    unittest.main()
