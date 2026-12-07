"""Tests for the Stripe setup helpers. The Stripe CLI is always faked: these tests never run it.

    uv run python -m unittest discover -s scripts -v
"""

import json
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import init_stripe as st  # noqa: E402
from init_ui import mask_secrets  # noqa: E402

# Obviously fake tokens that still match the real shapes.
SK = "sk_test_" "FAKEsecret0123456789abcd"
RK = "rkcs_test_" "FAKErestricted0123456789wxyz"
PK = "pk_test_" "FAKEpublishable0123456789efgh"
WH = "whsec_" "FAKEwebhook0123456789ijkl"
RL = "rk_live_" "FAKEnotused0123456789"
CLAIM = "https://dashboard.stripe.com/onboard_sandbox/FAKECLAIM"

CLAIMABLE_PROFILE = f"""\
[default]
account_id = 'acct_1FAKE'
sandbox_claim_url = '{CLAIM}'
sandbox_expires_at = '2026-12-13'
test_mode_api_key = '{RK}'
"""
LOGGED_IN_PROFILE = f"""\
[default]
account_id = 'acct_1LIVE'
live_mode_api_key = '{RL}'
test_mode_api_key = '{SK}'
"""


class FakeRunner:
    """Stands in for subprocess: answers `config --list` and `sandboxes create` from canned text."""

    def __init__(self, profile="", create_stdout="", create_rc=0, create_stderr="", profile_after_create=None):
        self.profile, self.create_stdout, self.create_rc, self.create_stderr = profile, create_stdout, create_rc, create_stderr
        self.profile_after_create = profile_after_create
        self.calls: list[list[str]] = []

    def __call__(self, args):
        self.calls.append(list(args))
        if args[1:3] == ["config", "--list"]:
            return st.CliResult(0, self.profile)
        if args[1:3] == ["sandboxes", "create"]:
            if self.profile_after_create is not None:
                self.profile = self.profile_after_create
            return st.CliResult(self.create_rc, self.create_stdout, self.create_stderr)
        raise AssertionError(f"unexpected Stripe CLI call: {args}")

    def created(self) -> list[list[str]]:
        return [c for c in self.calls if c[1:3] == ["sandboxes", "create"]]


def fake_cli(runner: FakeRunner, installed=True) -> st.StripeCli:
    return st.StripeCli(runner=runner, which=lambda _: "/fake/bin/stripe" if installed else None)


class MaskTests(unittest.TestCase):
    def test_masks_every_key_shape_and_keeps_the_last_four(self):
        for token in (SK, RK, PK, WH):
            masked = mask_secrets(f"key={token}!")
            self.assertNotIn(token, masked)
            self.assertTrue(masked.endswith(f"{token[-4:]}!"), masked)
        self.assertEqual(mask_secrets(SK), "sk_test_…abcd")
        self.assertEqual(mask_secrets(RK), "rkcs_test_…wxyz")
        self.assertEqual(mask_secrets("rk_live_" + "a" * 30), "rk_live_…aaaa")

    def test_plain_text_and_short_values_are_untouched_or_fully_hidden(self):
        self.assertEqual(mask_secrets("nothing secret here, test_mode is fine"), "nothing secret here, test_mode is fine")
        self.assertEqual(mask_secrets("sk_test_short"), "sk_test_…")

    def test_keys_repr_never_leaks(self):
        self.assertNotIn(SK, repr(st.StripeKeys(SK, PK, WH)))
        self.assertNotIn(SK, str([st.StripeKeys(SK)]))


class KeyValidationTests(unittest.TestCase):
    def test_accepts_test_keys_only(self):
        for key in (SK, RK, "rk_test_" "FAKEabcdefgh1234"):
            self.assertIsNone(st.check_secret_key(key), key)
        self.assertIn("live keys are refused", st.check_secret_key("sk_live_" "FAKEabcdefgh1234"))
        self.assertIn("live keys are refused", st.check_secret_key("rk_live_" "FAKEabcdefgh1234"))
        self.assertIsNotNone(st.check_secret_key("not-a-key"))
        self.assertIsNotNone(st.check_secret_key(PK), "a publishable key is not a secret key")
        self.assertIsNone(st.check_publishable_key(PK))
        self.assertIsNotNone(st.check_publishable_key(SK))
        self.assertIn("live", st.check_publishable_key("pk_live_" "FAKEabcdefgh1234"))
        self.assertIsNone(st.check_webhook_secret(WH))
        self.assertIsNotNone(st.check_webhook_secret("whsec_"))

    def test_problems_lists_each_bad_key_and_a_missing_secret(self):
        self.assertEqual(st.StripeKeys(SK, PK, WH).problems(), [])
        problems = st.StripeKeys("", "bad", "bad").problems()
        self.assertEqual(len(problems), 3)
        self.assertTrue(any("required" in p for p in problems))

    def test_keys_from_flags_then_environment(self):
        env = {"STRIPE_SECRET_KEY": SK, "STRIPE_PUBLISHABLE_KEY": PK, "STRIPE_WEBHOOK_SECRET": WH}
        k = st.keys_from_sources({"secret_key": RK, "publishable_key": "", "webhook_secret": ""}, env)
        self.assertEqual((k.secret_key, k.publishable_key, k.webhook_secret), (RK, PK, WH))
        self.assertEqual(st.keys_from_sources({}, {}).env(), {})


class ParseTests(unittest.TestCase):
    def test_json_output(self):
        out = json.dumps({"sandbox": {"id": "acct_1", "claim_url": CLAIM, "expires_at": "2026-12-13",
                                      "api_keys": {"secret": SK, "publishable": PK}}})
        sb = st.parse_sandbox_output(out)
        self.assertEqual((sb.keys.secret_key, sb.keys.publishable_key), (SK, PK))
        self.assertEqual((sb.claim_url, sb.expires), (CLAIM, "2026-12-13"))

    def test_json_among_log_lines(self):
        out = "Provisioning...\n" + json.dumps({"test_mode_api_key": RK, "sandbox_claim_url": CLAIM}) + "\nDone\n"
        sb = st.parse_sandbox_output(out)
        self.assertEqual(sb.keys.secret_key, RK)
        self.assertEqual(sb.claim_url, CLAIM)

    def test_plain_text_fallback(self):
        sb = st.parse_sandbox_output(f"Sandbox ready.\nClaim it at {CLAIM} before 2026-12-13.\nSecret: {SK}\n")
        self.assertEqual(sb.keys.secret_key, SK)
        self.assertEqual(sb.claim_url, CLAIM)
        self.assertEqual(sb.expires, "2026-12-13")

    def test_garbage_yields_nothing(self):
        sb = st.parse_sandbox_output("whatever")
        self.assertEqual((sb.keys.secret_key, sb.claim_url), ("", ""))

    def test_profile(self):
        p = st.parse_cli_profile("color = ''\n" + CLAIMABLE_PROFILE + "\n[other]\nx = 'y'\n")
        self.assertEqual(p["sandbox_claim_url"], CLAIM)
        self.assertEqual(p["test_mode_api_key"], RK)
        self.assertNotIn("x", p)


class CliTests(unittest.TestCase):
    def test_login_detection(self):
        self.assertTrue(fake_cli(FakeRunner(LOGGED_IN_PROFILE)).logged_in())
        self.assertFalse(fake_cli(FakeRunner(CLAIMABLE_PROFILE)).logged_in(), "a claimable sandbox is not a login")
        self.assertFalse(fake_cli(FakeRunner("")).logged_in())

    def test_claimable_sandbox_uses_email_and_reads_the_profile_for_keys(self):
        runner = FakeRunner(profile="", create_stdout="Created.\n", profile_after_create=CLAIMABLE_PROFILE)
        sb = fake_cli(runner).create_sandbox("Demo Shop", "me@acme.test")
        self.assertEqual(runner.created(), [["/fake/bin/stripe", "sandboxes", "create", "--non-interactive", "--email", "me@acme.test"]])
        self.assertEqual((sb.keys.secret_key, sb.claim_url, sb.expires, sb.managed), (RK, CLAIM, "2026-12-13", False))

    def test_managed_sandbox_uses_the_project_name(self):
        out = json.dumps({"id": "acct_9", "keys": {"secret": SK, "publishable": PK}})
        runner = FakeRunner(LOGGED_IN_PROFILE, create_stdout=out)
        sb = fake_cli(runner).create_sandbox("Demo Shop", "")
        self.assertEqual(runner.created(), [["/fake/bin/stripe", "sandboxes", "create", "--non-interactive", "Demo Shop"]])
        self.assertEqual((sb.keys.secret_key, sb.managed), (SK, True))

    def test_managed_sandbox_never_borrows_the_profile_key(self):
        runner = FakeRunner(LOGGED_IN_PROFILE, create_stdout="created acct_9")
        with self.assertRaisesRegex(st.StripeSetupError, "stripe login"):
            fake_cli(runner).create_sandbox("Demo Shop", "")

    def test_failures(self):
        with self.assertRaisesRegex(st.StripeSetupError, "not installed"):
            fake_cli(FakeRunner(), installed=False).create_sandbox("X", "a@b.co")
        with self.assertRaisesRegex(st.StripeSetupError, "needs an email"):
            fake_cli(FakeRunner("")).create_sandbox("X", "")
        runner = FakeRunner("", create_rc=1, create_stderr="boom\nserver said no")
        with self.assertRaisesRegex(st.StripeSetupError, "server said no"):
            fake_cli(runner).create_sandbox("X", "a@b.co")

    def test_live_key_in_output_is_refused(self):
        runner = FakeRunner(LOGGED_IN_PROFILE, create_stdout="key rk_live_" "FAKEabcdefgh1234 " + SK)
        with self.assertRaises(st.StripeSetupError):
            fake_cli(runner).create_sandbox("X", "")

    def test_sandbox_args_for_the_plan(self):
        cli = fake_cli(FakeRunner(LOGGED_IN_PROFILE))
        self.assertEqual(cli.sandbox_args("Demo", "a@b.co"), ["stripe", "sandboxes", "create", "--non-interactive", "Demo"])
        self.assertEqual(cli.sandbox_args("Demo", "a@b.co", managed=False)[-2:], ["--email", "a@b.co"])


class EnvFileTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        (self.root / ".env.example").write_text("POSTGRES_USER=app\nSTRIPE_SECRET_KEY=\nSTRIPE_PUBLISHABLE_KEY=\n")

    def env(self) -> str:
        return (self.root / ".env").read_text()

    def test_creates_env_from_example_with_private_permissions(self):
        written, kept = st.write_env(self.root, {"STRIPE_SECRET_KEY": SK, "STRIPE_WEBHOOK_SECRET": WH})
        self.assertEqual((written, kept), (["STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET"], []))
        self.assertEqual(self.env(), f"POSTGRES_USER=app\nSTRIPE_SECRET_KEY={SK}\nSTRIPE_PUBLISHABLE_KEY=\nSTRIPE_WEBHOOK_SECRET={WH}\n")
        self.assertEqual(stat.S_IMODE((self.root / ".env").stat().st_mode), 0o600)

    def test_dry_run_writes_nothing(self):
        written, _ = st.write_env(self.root, {"STRIPE_SECRET_KEY": SK}, dry_run=True)
        self.assertEqual(written, ["STRIPE_SECRET_KEY"])
        self.assertFalse((self.root / ".env").exists())

    def test_never_overwrites_a_different_existing_value(self):
        (self.root / ".env").write_text("STRIPE_SECRET_KEY=sk_test_" "EXISTING0123456789\nOTHER=1\n")
        written, kept = st.write_env(self.root, {"STRIPE_SECRET_KEY": SK, "STRIPE_PUBLISHABLE_KEY": PK})
        self.assertEqual((written, kept), (["STRIPE_PUBLISHABLE_KEY"], ["STRIPE_SECRET_KEY"]))
        self.assertIn("STRIPE_SECRET_KEY=sk_test_" "EXISTING0123456789", self.env())
        self.assertIn("OTHER=1", self.env())

    def test_rewriting_the_same_value_is_not_a_conflict(self):
        st.write_env(self.root, {"STRIPE_SECRET_KEY": SK})
        self.assertEqual(st.write_env(self.root, {"STRIPE_SECRET_KEY": SK}), (["STRIPE_SECRET_KEY"], []))

    def test_gitignore_check(self):
        self.assertFalse(st.env_is_ignored(self.root))
        (self.root / ".gitignore").write_text("node_modules\n.env\n")
        self.assertTrue(st.env_is_ignored(self.root))


if __name__ == "__main__":
    unittest.main()
