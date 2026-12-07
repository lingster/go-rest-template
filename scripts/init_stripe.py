"""Optional Stripe setup for the init script: test keys into the project's root .env.

Three modes (init_core.STRIPE_CHOICES):
  none     nothing is written; the billing code stays in the project but is inert.
  sandbox  create a Stripe sandbox with the Stripe CLI and write its test keys.
  keys     take existing test keys (flags, environment, or hidden prompts).

Rules: only TEST keys are ever accepted, secrets are masked whenever shown (see init_ui.mask_secrets) and
the .env file is written with mode 600. The CLI is reached through an injectable runner, so tests never
call the real Stripe CLI. Standard library only.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from init_core import upsert_assignment

ENV_FILE = Path(".env")
ENV_EXAMPLE = Path(".env.example")

SECRET_KEY_RE = re.compile(r"^(?:sk|rk|rkcs)_test_[A-Za-z0-9]{8,}$")
PUBLISHABLE_KEY_RE = re.compile(r"^pk_test_[A-Za-z0-9]{8,}$")
WEBHOOK_SECRET_RE = re.compile(r"^whsec_[A-Za-z0-9]{8,}$")
LIVE_TOKEN_RE = re.compile(r"\b(?:sk|rk|rkcs|pk)_live_[A-Za-z0-9]+")
_FIND_SECRET = re.compile(r"\b(?:sk|rk|rkcs)_test_[A-Za-z0-9]{8,}")
_FIND_PUBLISHABLE = re.compile(r"\bpk_test_[A-Za-z0-9]{8,}")
_FIND_WEBHOOK = re.compile(r"\bwhsec_[A-Za-z0-9]{8,}")
_FIND_URL = re.compile(r"https://[^\s\"'<>]+")
_FIND_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[T ][0-9:.]+Z?)?")

CLAIM_WARNING = (
    "CLAIM THE SANDBOX BEFORE TESTING PAYMENTS: an unclaimed sandbox has charges_enabled=false, so the\n"
    "  hosted Checkout page spins forever. Open the claim URL, sign in or sign up, then run `stripe login`."
)
WEBHOOK_HINT = (
    "Local webhooks (run in a second terminal; it keeps running):\n"
    "    stripe listen --forward-to localhost:8080/api/v1/webhooks/stripe\n"
    "  then put the printed whsec_... secret in .env as STRIPE_WEBHOOK_SECRET\n"
    "  (`stripe listen --print-secret` prints just the secret)."
)


class StripeSetupError(Exception):
    """Stripe could not be set up as asked; nothing in the project has been changed yet."""


# ---------------------------------------------------------------- key validation

def check_secret_key(value: str) -> str | None:
    if LIVE_TOKEN_RE.search(value):
        return "live keys are refused here: use a test key (sk_test_..., rk_test_... or rkcs_test_...)"
    return None if SECRET_KEY_RE.match(value) else "expected a Stripe TEST secret key: sk_test_..., rk_test_... or rkcs_test_..."


def check_publishable_key(value: str) -> str | None:
    if LIVE_TOKEN_RE.search(value):
        return "live keys are refused here: use a test key (pk_test_...)"
    return None if PUBLISHABLE_KEY_RE.match(value) else "expected a Stripe TEST publishable key: pk_test_..."


def check_webhook_secret(value: str) -> str | None:
    return None if WEBHOOK_SECRET_RE.match(value) else "expected a webhook signing secret: whsec_..."


@dataclass
class StripeKeys:
    secret_key: str = ""
    publishable_key: str = ""
    webhook_secret: str = ""

    def __repr__(self) -> str:  # never leak secrets through logs or tracebacks
        return "StripeKeys(<hidden>)"

    def env(self) -> dict[str, str]:
        pairs = {"STRIPE_SECRET_KEY": self.secret_key, "STRIPE_PUBLISHABLE_KEY": self.publishable_key,
                 "STRIPE_WEBHOOK_SECRET": self.webhook_secret}
        return {k: v for k, v in pairs.items() if v}

    def problems(self) -> list[str]:
        out = []
        for label, value, check in (("secret key", self.secret_key, check_secret_key),
                                    ("publishable key", self.publishable_key, check_publishable_key),
                                    ("webhook secret", self.webhook_secret, check_webhook_secret)):
            if value and (msg := check(value)):
                out.append(f"stripe {label}: {msg}")
        if not self.secret_key:
            out.append("stripe secret key is required")
        return out


# ---------------------------------------------------------------- Stripe CLI

@dataclass
class Sandbox:
    keys: StripeKeys
    claim_url: str = ""
    expires: str = ""
    managed: bool = False  # created under a logged-in account (nothing to claim) vs. a claimable sandbox
    notes: list[str] = field(default_factory=list)


@dataclass
class CliResult:
    returncode: int
    stdout: str = ""
    stderr: str = ""


Runner = Callable[[list[str]], CliResult]


def run_process(args: list[str]) -> CliResult:
    """Default runner: capture output, never wait on stdin, give up after 3 minutes."""
    try:
        p = subprocess.run(args, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=180)
    except subprocess.TimeoutExpired:
        return CliResult(124, "", "timed out after 180s")
    except OSError as e:
        return CliResult(127, "", str(e))
    return CliResult(p.returncode, p.stdout, p.stderr)


def _strings(node) -> list[tuple[str, str]]:
    """All (key, string value) pairs of a parsed JSON document, depth first."""
    if isinstance(node, dict):
        return [pair for k, v in node.items() for pair in ([(k, v)] if isinstance(v, (str, int, float)) else _strings(v))]
    if isinstance(node, list):
        return [pair for v in node for pair in _strings(v)]
    return []


def _json_documents(text: str) -> list:
    """The whole text as JSON, else every line that is a JSON object (CLIs mix log lines with output)."""
    try:
        return [json.loads(text)]
    except ValueError:
        docs = []
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("{"):
                try:
                    docs.append(json.loads(line))
                except ValueError:
                    pass
        return docs


def parse_sandbox_output(text: str) -> Sandbox:
    """Pull test keys, the claim URL and the expiry out of `stripe sandboxes create` output.

    JSON is preferred; any other text is scanned for the same tokens, so a change of output format
    degrades to a text scan instead of failing. Values are matched by shape, not by key name.
    """
    pairs = [(k, str(v)) for doc in _json_documents(text) for k, v in _strings(doc)]
    haystack = "\n".join(v for _, v in pairs) if pairs else text

    def first(rx: re.Pattern, source: str = haystack) -> str:
        m = rx.search(source)
        return m.group(0) if m else ""

    claim = next((v for k, v in pairs if "claim" in k.lower() and v.startswith("https://")), "")
    if not claim:
        claim = next((u for u in _FIND_URL.findall(text) if "claim" in u or "onboard_sandbox" in u), "")
    expires = next((v for k, v in pairs if "expir" in k.lower()), "") or first(_FIND_DATE, text)
    return Sandbox(StripeKeys(first(_FIND_SECRET), first(_FIND_PUBLISHABLE), first(_FIND_WEBHOOK)), claim, expires.strip())


def parse_cli_profile(config_text: str) -> dict[str, str]:
    """`stripe config --list` (TOML) -> flat {key: value} of the [default] profile."""
    out: dict[str, str] = {}
    section = ""
    for line in config_text.splitlines():
        line = line.strip()
        if m := re.match(r"^\[(.+)\]$", line):
            section = m.group(1)
        elif section == "default" and (m := re.match(r"^([\w-]+)\s*=\s*'?\"?([^'\"]*)'?\"?$", line)):
            out[m.group(1)] = m.group(2)
    return out


class StripeCli:
    def __init__(self, runner: Runner = run_process, which: Callable[[str], str | None] = shutil.which):
        self._run, self._which = runner, which

    @property
    def path(self) -> str | None:
        return self._which("stripe")

    def available(self) -> bool:
        return self.path is not None

    def profile(self) -> dict[str, str]:
        r = self._run([self.path or "stripe", "config", "--list"])
        return parse_cli_profile(r.stdout) if r.returncode == 0 else {}

    def logged_in(self) -> bool:
        """True for a real `stripe login` (a live-mode key); a claimable sandbox profile has only a test key."""
        p = self.profile()
        return bool(p.get("live_mode_api_key")) or (bool(p.get("test_mode_api_key")) and not p.get("sandbox_claim_url"))

    def sandbox_args(self, name: str, email: str, managed: bool | None = None) -> list[str]:
        """The `stripe sandboxes create` command: managed (logged in) takes a name, claimable takes an email."""
        managed = self.logged_in() if managed is None else managed
        tail = [name] if managed else ["--email", email]
        return ["stripe", "sandboxes", "create", "--non-interactive", *tail]

    def create_sandbox(self, name: str, email: str) -> Sandbox:
        """Create a sandbox. Managed (logged-in CLI) or, otherwise, a claimable one tied to `email`."""
        if not self.available():
            raise StripeSetupError("the Stripe CLI is not installed (https://docs.stripe.com/stripe-cli); "
                                   "install it, or use --stripe keys / --stripe none")
        managed = self.logged_in()
        if not managed and not email:
            raise StripeSetupError("a claimable sandbox needs an email (--stripe-email)")
        r = self._run([self.path, *self.sandbox_args(name, email, managed)[1:]])
        if r.returncode != 0:
            detail = (r.stderr or r.stdout).strip().splitlines()[-1:] or ["no output"]
            raise StripeSetupError(f"`stripe sandboxes create` failed (exit {r.returncode}): {detail[0]}")
        sandbox = parse_sandbox_output(r.stdout)
        sandbox.managed = managed
        if not managed:
            # A claimable sandbox saves its keys and claim details to the CLI profile; use them when the
            # command output did not carry them. (Not for a managed one: the profile then holds the
            # logged-in account's own key, not the new sandbox's.)
            profile = self.profile()
            sandbox.keys.secret_key = sandbox.keys.secret_key or profile.get("test_mode_api_key", "")
            sandbox.claim_url = sandbox.claim_url or profile.get("sandbox_claim_url", "")
            sandbox.expires = sandbox.expires or profile.get("sandbox_expires_at", "")
        if LIVE_TOKEN_RE.search(r.stdout) or not SECRET_KEY_RE.match(sandbox.keys.secret_key):
            hint = ("run `stripe login`, select the new sandbox, then re-run with --stripe keys" if managed
                    else "create one yourself with `stripe sandboxes create` and re-run with --stripe keys")
            raise StripeSetupError(f"the Stripe CLI output has no usable test secret key; {hint}")
        return sandbox


# ---------------------------------------------------------------- keys from flags, environment or prompts

def keys_from_sources(flags: dict[str, str], environ: dict[str, str] | None = None) -> StripeKeys:
    """Flag values win; the standard STRIPE_* variables fill the gaps (keeps secrets off the command line)."""
    env = os.environ if environ is None else environ
    pick = lambda flag, var: (flags.get(flag) or env.get(var, "")).strip()  # noqa: E731
    return StripeKeys(pick("secret_key", "STRIPE_SECRET_KEY"), pick("publishable_key", "STRIPE_PUBLISHABLE_KEY"),
                      pick("webhook_secret", "STRIPE_WEBHOOK_SECRET"))


# ---------------------------------------------------------------- .env

def write_env(root: Path, pairs: dict[str, str], dry_run: bool = False) -> tuple[list[str], list[str]]:
    """Set `pairs` in root/.env (created from .env.example), mode 600.

    Returns (written, kept): a key that already has a different non-empty value is kept, never overwritten.
    """
    env_path, example = root / ENV_FILE, root / ENV_EXAMPLE
    if env_path.exists():
        text = env_path.read_text(encoding="utf-8")
    else:
        text = example.read_text(encoding="utf-8") if example.exists() else ""
    written, kept = [], []
    for key, value in pairs.items():
        current = re.search(rf"^{re.escape(key)}[ \t]*=[ \t]*(.*)$", text, flags=re.M)
        if current and current.group(1).strip() not in ("", value):
            kept.append(key)
            continue
        text = upsert_assignment(text, key, value)
        written.append(key)
    if not dry_run and written:
        env_path.touch(mode=0o600, exist_ok=True)
        env_path.chmod(0o600)
        env_path.write_text(text, encoding="utf-8")
    return written, kept


def env_is_ignored(root: Path) -> bool:
    gitignore = root / ".gitignore"
    return gitignore.exists() and any(line.strip() in (".env", "/.env") for line in gitignore.read_text().splitlines())
