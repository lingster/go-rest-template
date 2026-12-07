"""Tests for the wizard: scripted answers through the injected `ask`, no terminal and no Stripe CLI.

    uv run python -m unittest discover -s scripts -v
"""

import argparse
import contextlib
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import init_core as core  # noqa: E402
import init_project as ip  # noqa: E402
import init_stripe as st  # noqa: E402
import init_ui as ui  # noqa: E402
import init_wizard as wz  # noqa: E402
from test_init_stripe import CLAIMABLE_PROFILE, LOGGED_IN_PROFILE, PK, SK, WH, FakeRunner, fake_cli  # noqa: E402


class Script:
    """A scripted user: answers `ask` prompts in order and keeps the full transcript."""

    def __init__(self, answers=(), secrets=()):
        self.answers, self.secrets = list(answers), list(secrets)
        self.prompts: list[tuple[str, str]] = []
        self.output: list[str] = []

    def ask(self, label, default):
        self.prompts.append((label, default))
        if not self.answers:
            raise AssertionError(f"wizard asked more than scripted: {label!r}")
        return self.answers.pop(0)

    def ask_secret(self, label):
        self.prompts.append((label, "<hidden>"))
        if not self.secrets:
            raise AssertionError(f"wizard asked for an unscripted secret: {label!r}")
        return self.secrets.pop(0)

    def console(self):
        return ui.Console(self.ask, self.ask_secret, self.output.append)

    @property
    def transcript(self) -> str:
        return "\n".join(self.output)

    def labels(self) -> str:
        return "\n".join(label for label, _ in self.prompts)


def args(*argv) -> argparse.Namespace:
    return ip.parse_args(list(argv))


def rejected(*argv) -> bool:
    """True when argparse refuses the arguments (its usage message is swallowed)."""
    with contextlib.redirect_stderr(io.StringIO()):
        try:
            ip.parse_args(list(argv))
        except SystemExit:
            return True
    return False


def run_wizard(script, *argv, interactive=True, cli=None, git_email=lambda: "", environ=None):
    cli = cli or fake_cli(FakeRunner())
    wizard = wz.Wizard(args(*argv), script.console(), cli, interactive, find_git_email=git_email, environ=environ or {})
    return wizard.run()


class ConsoleTests(unittest.TestCase):
    def test_text_takes_the_default_on_enter_and_retries_bad_values(self):
        s = Script(["", "Bad Value", "good-value"])
        c = s.console()
        check = wz.validator("slug")
        self.assertEqual(c.text("Slug", "dflt", check), "dflt")
        self.assertEqual(c.text("Slug", "dflt", check), "good-value")
        self.assertIn("! invalid: lowercase letters, digits and dashes", s.transcript)

    def test_yes_no_accepts_variants_and_defaults(self):
        s = Script(["Yes", "n", "", "", "maybe", "y"])
        c = s.console()
        self.assertTrue(c.yes_no("A?"))
        self.assertFalse(c.yes_no("B?", True))
        self.assertFalse(c.yes_no("C?"))
        self.assertTrue(c.yes_no("D?", True))
        self.assertTrue(c.yes_no("E?"))
        self.assertIn("please answer y or n", s.transcript)
        self.assertEqual([p[0] for p in s.prompts][:2], ["A? [y/N]", "B? [Y/n]"])

    def test_menu_by_number_and_by_name_with_default(self):
        s = Script(["2", "keys", "", "9", "1"])
        c = s.console()
        self.assertEqual(c.choose("Pick", wz.STRIPE_OPTIONS, "none"), "sandbox")
        self.assertEqual(c.choose("Pick", wz.STRIPE_OPTIONS, "none"), "keys")
        self.assertEqual(c.choose("Pick", wz.STRIPE_OPTIONS, "none"), "none")
        self.assertEqual(c.choose("Pick", wz.STRIPE_OPTIONS, "none"), "none")
        self.assertIn("1) none", s.transcript)
        self.assertIn("enter a number from 1 to 3", s.transcript)

    def test_secret_uses_hidden_input_and_checks_it(self):
        s = Script(secrets=["nope", SK])
        self.assertEqual(s.console().secret("Key", st.check_secret_key), SK)
        self.assertEqual(s.prompts, [("Key (input hidden): ", "<hidden>")] * 2)
        self.assertNotIn(SK, s.transcript)

    def test_gives_up_after_too_many_bad_answers(self):
        s = Script(["x"] * 50)
        with self.assertRaises(ui.WizardError):
            s.console().text("Slug", "", lambda v: "never ok")

    def test_output_is_masked(self):
        s = Script()
        s.console().say(f"key {SK}")
        self.assertEqual(s.output, ["key sk_test_…abcd"])


class InteractiveFlowTests(unittest.TestCase):
    def test_all_defaults(self):
        # name, tagline, site, owner, slug, author, email, derive?, google?, dark?, stripe menu, apple
        s = Script(["Demo Shop", "", "", "acme"] + [""] * 3 + ["", "", "", "", ""])
        a = run_wizard(s)
        cfg = a.settings
        self.assertEqual((cfg.name, cfg.slug, cfg.owner, cfg.go_module), ("Demo Shop", "demo-shop", "acme", "github.com/acme/demo-shop/backend"))
        self.assertEqual((cfg.dart_package, cfg.bundle_id, cfg.worker), ("demo_shop", "com.acme.demoshop", "demo-shop"))
        self.assertFalse(cfg.dark_mode, "light only is the default")
        self.assertEqual(cfg.stripe, "none")
        self.assertEqual(a.keys.env(), {})
        self.assertEqual(a.missing, [])
        self.assertEqual(cfg.validate(), [])
        for n in range(1, wz.STEPS + 1):
            self.assertIn(f"Step {n}/{wz.STEPS}:", s.transcript)
        self.assertIn("Step 2/7: Identity", s.transcript)
        self.assertIn("Does the webapp need a dark mode? [y/N]", s.labels())

    def test_full_session_with_dark_mode_google_and_keys(self):
        s = Script(
            ["Demo Shop", "Sell more", "https://demo.test", "acme", "", "Acme Ltd", "dev@acme.test",
             "y",  # derive package names
             "y", "111-web.apps.googleusercontent.com", "",  # google: web id, no iOS id
             "yes",  # dark mode
             "3",  # stripe: keys
             "ABCDE12345"],  # apple team id
            secrets=[SK, "", WH])
        a = run_wizard(s)
        cfg = a.settings
        self.assertEqual((cfg.tagline, cfg.site_url, cfg.author, cfg.email), ("Sell more", "https://demo.test", "Acme Ltd", "dev@acme.test"))
        self.assertEqual((cfg.google_web_client_id, cfg.google_ios_client_id, cfg.apple_team_id), ("111-web.apps.googleusercontent.com", "", "ABCDE12345"))
        self.assertTrue(cfg.dark_mode)
        self.assertEqual(cfg.stripe, "keys")
        self.assertEqual(a.keys.env(), {"STRIPE_SECRET_KEY": SK, "STRIPE_WEBHOOK_SECRET": WH})
        self.assertNotIn(SK, s.transcript + s.labels())
        self.assertNotIn(WH, s.transcript + s.labels())

    def test_bad_answers_are_reprompted_inline(self):
        s = Script(["Demo", "", "http://insecure.test", "https://ok.test", "acme", "Bad Slug", "demo", "", "not-an-email", "me@acme.test",
                    "y", "", "", "", ""])
        a = run_wizard(s)
        self.assertEqual((a.settings.site_url, a.settings.slug, a.settings.email), ("https://ok.test", "demo", "me@acme.test"))
        self.assertEqual(s.transcript.count("! invalid:"), 3)

    def test_custom_package_names(self):
        s = Script(["Demo", "", "", "acme", "", "", "", "n", "github.com/acme/x/backend", "mine", "com.acme.mine", "mine-worker", "", "", "", ""])
        cfg = run_wizard(s).settings
        self.assertEqual((cfg.go_module, cfg.dart_package, cfg.bundle_id, cfg.worker), ("github.com/acme/x/backend", "mine", "com.acme.mine", "mine-worker"))

    def test_flags_are_never_asked_again(self):
        s = Script(["", "", "", ""])  # tagline, site url, derive?, google? ... then the rest default
        s.answers = [""] * 8
        a = run_wizard(s, "--name", "Demo Shop", "--owner", "acme", "--author", "A", "--email", "a@b.co", "--dark-mode", "yes",
                       "--stripe", "none", "--slug", "demo")
        labels = s.labels()
        for gone in ("App name", "GitHub owner", "Copyright holder", "contact email", "dark mode", "Add Stripe billing", "Repository slug"):
            self.assertNotIn(gone, labels)
        self.assertIn("(--name)", s.transcript)
        self.assertTrue(a.settings.dark_mode)
        self.assertEqual(a.settings.slug, "demo")


class StripeStepTests(unittest.TestCase):
    def test_sandbox_unavailable_cli_is_not_offered(self):
        s = Script(["Demo", "", "", "acme", "", "", "", "y", "n", "n", "2", "1", ""])
        a = run_wizard(s, cli=fake_cli(FakeRunner(), installed=False))
        self.assertEqual(a.settings.stripe, "none")
        self.assertIn("Stripe CLI is not installed", s.transcript)

    def test_sandbox_logged_in_needs_no_email(self):
        s = Script(["Demo", "", "", "acme", "", "", "", "y", "n", "n", "sandbox", ""])
        a = run_wizard(s, cli=fake_cli(FakeRunner(LOGGED_IN_PROFILE)))
        self.assertEqual((a.settings.stripe, a.settings.stripe_email), ("sandbox", ""))
        self.assertIn("logged in", s.transcript)
        self.assertNotIn("claim the sandbox with", s.labels())

    def test_sandbox_not_logged_in_asks_for_the_claim_email_with_git_default(self):
        s = Script(["Demo", "", "", "acme", "", "", "", "y", "n", "n", "sandbox", "", ""])
        a = run_wizard(s, cli=fake_cli(FakeRunner(CLAIMABLE_PROFILE)), git_email=lambda: "me@git.test")
        self.assertEqual(a.settings.stripe_email, "me@git.test")
        self.assertIn(("  Email to claim the sandbox with", "me@git.test"), s.prompts)

    def test_keys_prefix_is_validated_and_live_keys_refused(self):
        s = Script(["Demo", "", "", "acme", "", "", "", "y", "n", "n", "keys", ""],
                   secrets=["sk_live_" "FAKEabcdefgh1234", "pk_test_wrong-kind", SK, PK, ""])
        a = run_wizard(s)
        self.assertEqual(a.keys.secret_key, SK)
        self.assertEqual(a.keys.publishable_key, PK)
        self.assertIn("live keys are refused", s.transcript)
        self.assertEqual(s.transcript.count("! "), 2)

    def test_keys_from_flags_and_environment_need_no_prompt(self):
        s = Script(["Demo", "", "", "acme", "", "", "", "y", "n", "n", ""])
        a = run_wizard(s, "--stripe", "keys", "--stripe-secret-key", SK, environ={"STRIPE_WEBHOOK_SECRET": WH})
        self.assertEqual(a.keys.env(), {"STRIPE_SECRET_KEY": SK, "STRIPE_WEBHOOK_SECRET": WH})
        self.assertEqual(s.secrets, [])


class NonInteractiveTests(unittest.TestCase):
    def test_defaults_for_everything_not_given(self):
        s = Script()
        a = run_wizard(s, "--name", "6-Pack App", "--owner", "acme", interactive=False)
        self.assertEqual(a.missing, [])
        self.assertEqual((a.settings.slug, a.settings.dart_package, a.settings.bundle_id), ("6-pack-app", "six_pack_app", "com.acme.sixpackapp"))
        self.assertEqual((a.settings.dark_mode, a.settings.stripe), (False, "none"))
        self.assertEqual(s.prompts, [])

    def test_missing_required_values_are_reported(self):
        a = run_wizard(Script(), interactive=False)
        self.assertEqual(sorted(a.missing), ["--name", "--owner"])

    def test_sandbox_needs_an_email_unless_logged_in(self):
        base = ["--name", "X", "--owner", "o", "--stripe", "sandbox"]
        self.assertEqual(run_wizard(Script(), *base, interactive=False, cli=fake_cli(FakeRunner(CLAIMABLE_PROFILE))).missing, ["--stripe-email"])
        self.assertEqual(run_wizard(Script(), *base, interactive=False, cli=fake_cli(FakeRunner(LOGGED_IN_PROFILE))).missing, [])
        a = run_wizard(Script(), *base, "--stripe-email", "a@b.co", interactive=False, cli=fake_cli(FakeRunner(CLAIMABLE_PROFILE)))
        self.assertEqual((a.missing, a.settings.stripe_email), ([], "a@b.co"))


class CliParsingTests(unittest.TestCase):
    def test_yes_aliases_and_defaults(self):
        for flag in ("-y", "--yes", "--non-interactive"):
            self.assertTrue(args(flag).yes, flag)
        a = args()
        self.assertEqual((a.yes, a.dry_run, a.dark_mode, a.stripe), (False, False, None, None))

    def test_dark_mode_values(self):
        for text, want in (("yes", True), ("no", False), ("Y", True), ("n", False), ("true", True), ("off", False)):
            self.assertIs(args("--dark-mode", text).dark_mode, want, text)
        self.assertTrue(rejected("--dark-mode", "maybe"))

    def test_stripe_choices(self):
        for choice in core.STRIPE_CHOICES:
            self.assertEqual(args("--stripe", choice).stripe, choice)
        self.assertTrue(rejected("--stripe", "paypal"))

    def test_every_wizard_field_has_a_flag(self):
        ns = vars(args())
        for dest in ("name", "tagline", "site_url", "owner", "slug", "author", "email", "go_module", "dart_package", "bundle_id",
                     "worker", "google_web_client_id", "google_ios_client_id", "dark_mode", "stripe", "stripe_email",
                     "stripe_secret_key", "stripe_publishable_key", "stripe_webhook_secret", "apple_team_id"):
            self.assertIn(dest, ns)


class TableTests(unittest.TestCase):
    def test_render_table_wraps_and_aligns(self):
        table = wz.render_table([("Name", "Demo"), ("Note", "line one\nline two " + "x" * 100)], width=20)
        lines = table.splitlines()
        self.assertEqual(len({len(line) for line in lines}), 1, "all rows are the same width")
        self.assertIn("| Name | Demo", table)
        self.assertTrue(any(line.startswith("  |      | line two") for line in lines))


if __name__ == "__main__":
    unittest.main()
