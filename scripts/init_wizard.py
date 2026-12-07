"""The question flow of init_project.py: numbered steps, flags first, prompts for the rest.

Every question has a CLI flag (see init_project.parse_args). A value given as a flag is never asked again;
in non-interactive mode the remaining questions take their defaults and the few required values are
reported as missing instead. Nothing here touches the project: it only returns the answers.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import textwrap
from dataclasses import dataclass, field
from typing import Callable

import init_core as core
import init_stripe as stripe
from init_ui import Console, Option

STEPS = 7
REQUIRED_NON_INTERACTIVE = {"name": "--name", "owner": "--owner"}

STRIPE_OPTIONS = [
    Option("none", "no keys; the billing code stays in the project but is inert"),
    Option("sandbox", "create a Stripe test sandbox with the Stripe CLI and write its keys to .env"),
    Option("keys", "paste your existing Stripe test keys (input hidden)"),
]

BANNER = """\
============================================================
  New project wizard
============================================================
  Answer each question, or press Enter to accept the [default].
  Every question also has a command line flag (--help).
  Nothing is changed until you confirm the summary; Ctrl-C quits safely.
"""


@dataclass
class Answers:
    settings: core.Settings
    keys: stripe.StripeKeys = field(default_factory=stripe.StripeKeys)
    missing: list[str] = field(default_factory=list)  # required flags absent in non-interactive mode


def git_email() -> str:
    try:
        p = subprocess.run(["git", "config", "user.email"], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return p.stdout.strip() if p.returncode == 0 else ""


def validator(key: str) -> Callable[[str], str | None]:
    """Inline check for a Settings field, built from the same table Settings.validate uses."""
    pattern, hint = core.VALIDATORS.get(key, (None, ""))

    def check(value: str) -> str | None:
        if not value:
            return None if key in core.OPTIONAL else "this value is required"
        return None if pattern is None or re.match(pattern, value) else f"invalid: {hint}"

    return check


class Wizard:
    def __init__(self, args: argparse.Namespace, console: Console, cli: stripe.StripeCli,
                 interactive: bool, find_git_email: Callable[[], str] = git_email,
                 environ: dict[str, str] | None = None):
        self.args, self.c, self.cli, self.interactive = args, console, cli, interactive
        self.find_git_email, self.environ = find_git_email, environ
        self.missing: list[str] = []
        self._step = 0

    # ------------------------------------------------------------ plumbing
    def step(self, title: str) -> None:
        self._step += 1
        self.c.say(f"\nStep {self._step}/{STEPS}: {title}")

    def field(self, key: str, label: str, default: str) -> str:
        """Flag if given, else a validated prompt (interactive) or the default."""
        flagged = getattr(self.args, key, None)
        if flagged:
            self.c.say(f"  {label}: {flagged}  (--{key.replace('_', '-')})")
            return flagged
        if self.interactive:
            return self.c.text(f"  {label}", default, validator(key))
        if key in REQUIRED_NON_INTERACTIVE:
            self.missing.append(REQUIRED_NON_INTERACTIVE[key])
        return default

    def toggle(self, flagged: bool | None, question: str, default: bool = False) -> bool:
        if flagged is not None:
            self.c.say(f"  {question} {'yes' if flagged else 'no'}  (flag)")
            return flagged
        return self.c.yes_no(f"  {question}", default) if self.interactive else default

    # ------------------------------------------------------------ flow
    def run(self) -> Answers:
        a = self.args
        if self.interactive:
            self.c.say(BANNER)

        self.step("Project")
        name = self.field("name", "App name", "My SaaS App")
        tagline = self.field("tagline", "One-line pitch (landing page, search results)", core.DEFAULT_TAGLINE)
        site_url = self.field("site_url", "Public https URL of the landing page", core.DEFAULT_SITE_URL)

        self.step("Identity")
        owner = self.field("owner", "GitHub owner (user or organisation)", core.TEMPLATE_OWNER)
        slug = self.field("slug", "Repository slug", core.slugify(name))
        author = self.field("author", "Copyright holder (LICENSE)", core.TEMPLATE_AUTHOR)
        email = self.field("email", "API contact email (swagger, landing page)", core.TEMPLATE_EMAIL)

        self.step("Package names")
        derived = {"go_module": f"github.com/{owner}/{slug}/backend", "dart_package": core.default_dart_package(slug),
                   "bundle_id": core.default_bundle_id(owner, slug), "worker": core.default_worker(slug)}
        ask_derive = self.interactive and not any(getattr(a, k) for k in derived)
        custom = ask_derive and not self.c.yes_no(
            "  Derive the Go module, Dart package, bundle id and worker name from the answers above?", True)
        pkg = {}
        for key, default in derived.items():
            label = key.replace("_", " ").capitalize()
            if custom or getattr(a, key) or not self.interactive:
                pkg[key] = self.field(key, label, default)  # flag, prompt (custom) or default (non-interactive)
            else:
                self.c.say(f"  {label}: {default}")
                pkg[key] = default

        self.step("Sign in with Google (optional)")
        web_id, ios_id = a.google_web_client_id, a.google_ios_client_id
        if web_id:
            self.c.say(f"  Web client id: {web_id}  (--google-web-client-id)")
        elif self.interactive and self.c.yes_no("  Pre-configure Sign in with Google client ids?", False):
            web_id = self.c.text("  Web client id (xxx.apps.googleusercontent.com)", "", validator("google_web_client_id"))
            if not ios_id:
                ios_id = self.c.text("  iOS client id (Enter to skip)", "", validator("google_ios_client_id"))
        else:
            self.c.say("  Skipped: the code stays in and is disabled until GOOGLE_CLIENT_IDS is set.")

        self.step("Appearance")
        if a.dark_mode is None and self.interactive:
            self.c.say("  Answering no (the default) ships the webapp light only: dark.css is removed.")
        dark = self.toggle(a.dark_mode, "Does the webapp need a dark mode?")

        self.step("Billing (Stripe, optional)")
        mode, email_for_claim, keys = self.billing(email)

        self.step("Store release (optional)")
        apple = a.apple_team_id or (self.c.text("  Apple developer team id (Enter to skip)", "", validator("apple_team_id"))
                                    if self.interactive else "")

        settings = core.Settings(
            name=name, slug=slug, owner=owner, go_module=pkg["go_module"], dart_package=pkg["dart_package"],
            bundle_id=pkg["bundle_id"], worker=pkg["worker"], author=author, email=email,
            google_web_client_id=web_id.strip(), google_ios_client_id=ios_id.strip(), tagline=tagline,
            site_url=site_url, apple_team_id=apple.strip(), dark_mode=dark, stripe=mode, stripe_email=email_for_claim)
        return Answers(settings, keys, self.missing)

    # ------------------------------------------------------------ billing
    def billing(self, author_email: str) -> tuple[str, str, stripe.StripeKeys]:
        a = self.args
        mode = a.stripe
        if mode:
            self.c.say(f"  Stripe: {mode}  (--stripe)")
        elif self.interactive:
            mode = self.pick_mode()
        else:
            mode = "none"
        if mode == "sandbox":
            return mode, self.sandbox_email(author_email), stripe.StripeKeys()
        if mode == "keys":
            return mode, "", self.collect_keys()
        self.c.say("  No keys will be written: billing is off (dev uses a mock checkout; prod reports it disabled).")
        return mode, "", stripe.StripeKeys()

    def pick_mode(self) -> str:
        while True:
            mode = self.c.choose("  Add Stripe billing?", STRIPE_OPTIONS, "none")
            if mode != "sandbox" or self.cli.available():
                return mode
            self.c.say("  ! the Stripe CLI is not installed (https://docs.stripe.com/stripe-cli); pick another option.")

    def sandbox_email(self, author_email: str) -> str:
        """The claim email. Not needed when the CLI is logged in (the sandbox then belongs to that account)."""
        given = self.args.stripe_email or ""
        if self.cli.available() and self.cli.logged_in():
            self.c.say("  Stripe CLI is logged in: the sandbox is created in your Stripe account.")
            return given
        if given:
            return given
        suggestion = self.find_git_email() or ("" if author_email == core.TEMPLATE_EMAIL else author_email)
        if self.interactive:
            self.c.say("  Not logged in to the Stripe CLI: a temporary, claimable sandbox will be created.")
            return self.c.text("  Email to claim the sandbox with", suggestion, validator("email"))
        if suggestion:
            self.c.say(f"  Claim email: {suggestion}  (from git config / --email)")
            return suggestion
        self.missing.append("--stripe-email")
        return ""

    def collect_keys(self) -> stripe.StripeKeys:
        a = self.args
        keys = stripe.keys_from_sources({"secret_key": a.stripe_secret_key, "publishable_key": a.stripe_publishable_key,
                                         "webhook_secret": a.stripe_webhook_secret}, self.environ)
        if not self.interactive or keys.secret_key:
            return keys  # supplied by flag or environment: do not ask for the rest
        optional = lambda check: (lambda v: None if not v else check(v))  # noqa: E731
        self.c.say("  Use TEST keys (Dashboard > Developers > API keys). Live keys are refused.")
        keys.secret_key = self.c.secret("  Secret key (sk_test_...)", stripe.check_secret_key)
        keys.publishable_key = self.c.secret("  Publishable key pk_test_... (Enter to skip)", optional(stripe.check_publishable_key))
        keys.webhook_secret = self.c.secret("  Webhook signing secret whsec_... (Enter to skip)", optional(stripe.check_webhook_secret))
        return keys


# ---------------------------------------------------------------- summary

def render_table(rows: list[tuple[str, str]], width: int = 72) -> str:
    """ASCII table; long or multi-line values wrap onto continuation rows with an empty first cell."""
    expanded = []
    for key, value in rows:
        lines = [part for line in value.splitlines() or [""] for part in textwrap.wrap(line, width) or [""]]
        expanded += [(key if i == 0 else "", line) for i, line in enumerate(lines)]
    kw = max(len(k) for k, _ in expanded)
    vw = max(len(v) for _, v in expanded)
    rule = f"  +-{'-' * kw}-+-{'-' * vw}-+"
    body = [f"  | {k:<{kw}} | {v:<{vw}} |" for k, v in expanded]
    return "\n".join([rule, *body, rule])
