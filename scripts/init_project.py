#!/usr/bin/env python3
"""Turn a fresh copy of go-rest-template into your own project.

Renames the Go module, app/API display name, Flutter package and bundle id,
Cloudflare worker name, author and contact email, moves the Android
MainActivity to the new package folder and regenerates the swagger docs.
It also applies two optional choices: webapp dark mode (default: light only)
and Stripe billing (none / sandbox / keys, default none).

Run it once, from the repository root, right after creating your project:

    uv run python scripts/init_project.py            # step-by-step wizard
    uv run python scripts/init_project.py --name "6-Pack App" --owner lingster --yes \\
        --dark-mode no --stripe sandbox --stripe-email you@example.com   # no prompts
    uv run python scripts/init_project.py --dry-run  # print the plan, change nothing

Every wizard question has a flag (see --help). `copier copy` runs it automatically
(see copier.yml). Standard library only, so plain python3 works too.
"""

from __future__ import annotations

import argparse
import datetime
import getpass
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import init_stripe as stripe
import init_wizard as wizard
from init_core import (  # noqa: F401  (re-exported: tests and callers use them as init_project.<name>)
    DEFAULT_SITE_URL, DEFAULT_TAGLINE, OPTIONAL, STRIPE_CHOICES, TEMPLATE_ANDROID_ID, TEMPLATE_AUTHOR,
    TEMPLATE_DART_PACKAGE, TEMPLATE_EMAIL, TEMPLATE_GO_MODULE, TEMPLATE_IOS_ID, TEMPLATE_NAMES, TEMPLATE_OWNER,
    TEMPLATE_SLUG, TEMPLATE_WORKER, VALIDATORS, Settings, default_bundle_id, default_dart_package, default_worker,
    set_assignment, slugify,
)
from init_theme import ThemeResult, configure_dark_mode
from init_ui import Console, WizardError, parse_yes_no, prompt

ROOT = Path(__file__).resolve().parent.parent

TEMPLATE_ONLY = re.compile(r"<!-- template-only:start -->.*?<!-- template-only:end -->\n?", re.S)
KOTLIN_DIR = Path("flutter_app/android/app/src/main/kotlin")
SKIP_DIRS = {".git", "node_modules", ".dart_tool", "build", ".svelte-kit", ".wrangler", "bin", "data", "__pycache__"}
GENERATOR_FILES = (
    Path("copier.yml"), Path(".github/workflows/template.yml"),
    *(Path("scripts") / f"{name}.py" for name in (
        "init_project", "init_core", "init_ui", "init_wizard", "init_stripe", "init_theme",
        "test_init_project", "test_init_wizard", "test_init_stripe", "test_init_theme")),
)
# ---------------------------------------------------------------- input

def _yes_no(text: str) -> bool:
    value = parse_yes_no(text)
    if value is None:
        raise argparse.ArgumentTypeError(f"'{text}' is not yes or no")
    return value


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ident = p.add_argument_group("project identity (each one is a wizard question)")
    ident.add_argument("--name", help='display name, e.g. "6-Pack App" (required with --yes)')
    ident.add_argument("--slug", help="repo/project slug (default: from name)")
    ident.add_argument("--owner", help="GitHub owner, user or org (required with --yes)")
    ident.add_argument("--go-module", help="Go module path (default: github.com/<owner>/<slug>/backend)")
    ident.add_argument("--dart-package", help="Flutter/Dart package name")
    ident.add_argument("--bundle-id", help="Android application id and iOS bundle id")
    ident.add_argument("--worker", help="Cloudflare worker name for the webapp")
    ident.add_argument("--author", help="copyright holder for LICENSE")
    ident.add_argument("--email", help="API contact email shown in swagger")
    ident.add_argument("--tagline", help=f'one-line pitch for the landing page and web app (default: "{DEFAULT_TAGLINE}")')
    ident.add_argument("--site-url", help=f"public URL of the landing page, https (default: {DEFAULT_SITE_URL})")

    opt = p.add_argument_group("optional features")
    opt.add_argument("--google-web-client-id", default="",
                     help="Google web OAuth client id; enables Sign in with Google in the generated .env/config examples")
    opt.add_argument("--google-ios-client-id", default="", help="Google iOS OAuth client id (optional)")
    opt.add_argument("--apple-team-id", default="",
                     help="Apple developer team id (10 chars) baked into tool/fastlane/app_config.rb; optional, "
                          "else set the APPLE_TEAM_ID repo variable")
    opt.add_argument("--dark-mode", type=_yes_no, metavar="yes|no",
                     help="ship the webapp dark theme? no (the default) = light only")
    opt.add_argument("--stripe", choices=STRIPE_CHOICES,
                     help="Stripe billing: none (default), sandbox (create one with the Stripe CLI) or keys (use your own test keys)")
    opt.add_argument("--stripe-email", help="email to claim a new Stripe sandbox with (default: git user.email)")
    opt.add_argument("--stripe-secret-key", default="",
                     help="Stripe TEST secret key for --stripe keys (default: $STRIPE_SECRET_KEY; prefer the variable, "
                          "arguments show up in `ps` and shell history)")
    opt.add_argument("--stripe-publishable-key", default="", help="Stripe TEST publishable key (default: $STRIPE_PUBLISHABLE_KEY)")
    opt.add_argument("--stripe-webhook-secret", default="", help="Stripe webhook signing secret (default: $STRIPE_WEBHOOK_SECRET)")

    run = p.add_argument_group("how to run")
    run.add_argument("-y", "--yes", "--non-interactive", dest="yes", action="store_true",
                     help="no prompts: use flags, take defaults for the rest, fail if --name/--owner are missing")
    run.add_argument("--dry-run", action="store_true", help="print the plan, change and create nothing")
    run.add_argument("--skip-docs", action="store_true", help="don't regenerate swagger (make docs)")
    run.add_argument("--keep-generator", action="store_true", help="keep copier.yml and this script afterwards")
    return p.parse_args(argv)


# ---------------------------------------------------------------- actions

def text_files(root: Path):
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if path.is_dir() or any(part in SKIP_DIRS for part in rel.parts) or rel in GENERATOR_FILES:
            continue
        try:
            yield path, path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # binary or unreadable


def rewrite_files(root: Path, pairs: list[tuple[str, str]], dry_run: bool) -> int:
    changed = 0
    for path, text in text_files(root):
        new = TEMPLATE_ONLY.sub("", text)  # drop "how to use this template" docs
        for old, repl in pairs:
            new = new.replace(old, repl)
        if new != text:
            changed += 1
            if not dry_run:
                path.write_text(new, encoding="utf-8")
    return changed


def reversed_client_id(client_id: str) -> str:
    """'1234-abc.apps.googleusercontent.com' -> 'com.googleusercontent.apps.1234-abc' (iOS URL scheme)."""
    return ".".join(reversed(client_id.split(".")))


def _set_json_string(text: str, key: str, value: str) -> str:
    return re.sub(rf'("{re.escape(key)}": )"[^"]*"', lambda m: f'{m.group(1)}"{value}"', text)


def configure_google(root: Path, s: Settings, dry_run: bool) -> list[str]:
    """Pre-fill the Sign in with Google examples. No-op unless a web client id was given.

    The code ships in every project and stays disabled while GOOGLE_CLIENT_IDS is empty; client IDs are
    public identifiers, so writing them to the *.example files is fine (never put client secrets anywhere).
    """
    web, ios = s.google_web_client_id, s.google_ios_client_id
    if not web:
        return []

    def env_ids(t: str) -> str:
        return set_assignment(t, "GOOGLE_CLIENT_IDS", ",".join(i for i in (web, ios) if i))

    def app_json(t: str) -> str:
        t = _set_json_string(t, "GOOGLE_SERVER_CLIENT_ID", web)
        return _set_json_string(t, "GOOGLE_IOS_CLIENT_ID", ios) if ios else t

    def xcconfig(t: str) -> str:
        t = set_assignment(t, "GOOGLE_SERVER_CLIENT_ID", web)
        if ios:
            t = set_assignment(t, "GOOGLE_IOS_CLIENT_ID", ios)
            t = set_assignment(t, "GOOGLE_REVERSED_CLIENT_ID", reversed_client_id(ios))
        return t

    edits = {
        "backend/.env.example": env_ids,
        "webapp/.env.example": lambda t: set_assignment(t, "PUBLIC_GOOGLE_SIGNIN", "true"),
        "flutter_app/config/app.example.json": app_json,
        "flutter_app/ios/Flutter/Google.xcconfig": xcconfig,
    }
    touched = []
    for rel, fn in edits.items():
        path = root / rel
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        new = fn(text)
        if new != text:
            touched.append(rel)
            if not dry_run:
                path.write_text(new, encoding="utf-8")
    return touched


# ---------------------------------------------------------------- landing page

LANDING_JSON = Path("backend/conf/landing.json")
WEBAPP_SEO = Path("webapp/src/lib/seo.ts")
WEBAPP_ROBOTS = Path("webapp/static/robots.txt")
LANDING_TITLE_MAX = 60  # keep in sync with backend/landing (search results truncate longer titles)


def site_origin(site_url: str) -> str:
    """'https://www.acme.test/path' -> 'https://www.acme.test'."""
    parts = urlsplit(site_url)
    return f"{parts.scheme}://{parts.netloc}"


def webapp_origin(site_url: str) -> str:
    """Conventional home of the web app: app.<landing host>, e.g. https://app.acme.test."""
    host = urlsplit(site_url).netloc
    return f"https://app.{host.removeprefix('www.')}"


def landing_title(name: str, tagline: str) -> str:
    title = f"{name} \u2013 {tagline}"
    return title if len(title) <= LANDING_TITLE_MAX else name


def apply_landing(data: dict, s: Settings, today: str) -> dict:
    """Return landing.json content filled from the settings (pure; edits the parsed JSON, not text)."""
    origin = site_origin(s.site_url)
    data["siteName"] = s.name
    data["url"] = origin + "/"
    data["title"] = landing_title(s.name, s.tagline)
    data["tagline"] = s.tagline
    data["lastModified"] = today
    data["ogImage"]["alt"] = f"{s.name}: {s.tagline}"
    data["hero"]["headline"] = s.tagline
    data["stores"]["heading"] = f"Get {s.name}"
    data["faq"]["items"][0]["question"] = f"What is {s.name}?"
    data["publisher"].update(name=s.author, email=s.email, url=origin)
    for link in data["footer"]["links"]:
        if link["label"] == "Web app":
            link["href"] = webapp_origin(s.site_url)
    return data


def ts_string(value: str) -> str:
    """A TypeScript string literal in the repo's prettier style (single quotes unless the text has one)."""
    escaped = value.replace("\\", "\\\\")
    return json.dumps(value, ensure_ascii=False) if "'" in value else "'" + escaped + "'"


def _set_ts_const(text: str, name: str, value: str) -> str:
    return re.sub(rf"^(export const {re.escape(name)} = )(?:'[^'\n]*'|\"[^\"\n]*\")", lambda m: m.group(1) + ts_string(value), text, flags=re.M)


def configure_landing(root: Path, s: Settings, dry_run: bool, today: str | None = None) -> list[str]:
    """Fill the landing page content and the webapp SEO constants from name, tagline and site URL."""
    today = today or datetime.date.today().isoformat()
    web = webapp_origin(s.site_url)

    def landing(t: str) -> str:
        return json.dumps(apply_landing(json.loads(t), s, today), indent=2, ensure_ascii=False) + "\n"

    def seo(t: str) -> str:
        for const, value in (("SITE_NAME", s.name), ("TAGLINE", s.tagline), ("WEB_ORIGIN", web), ("MAIN_SITE_URL", site_origin(s.site_url) + "/")):
            t = _set_ts_const(t, const, value)
        return t

    edits = {
        LANDING_JSON: landing,
        WEBAPP_SEO: seo,
        WEBAPP_ROBOTS: lambda t: re.sub(r"^Sitemap: .*$", f"Sitemap: {web}/sitemap.xml", t, flags=re.M),
    }
    touched = []
    for rel, fn in edits.items():
        path = root / rel
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        new = fn(text)
        if new != text:
            touched.append(str(rel))
            if not dry_run:
                path.write_text(new, encoding="utf-8")
    return touched
# --- store release ---------------------------------------------------------------
APP_CONFIG = Path("tool/fastlane/app_config.rb")
STORE_NAME_LIMIT = 30  # App Store / Play title limit (tool/fastlane/listing.rb)


def configure_apple(root: Path, s: Settings, dry_run: bool) -> bool:
    """Bake the optional Apple team id into the one app-config file of the release tooling."""
    path = root / APP_CONFIG
    if not s.apple_team_id or not path.exists():
        return False
    text = path.read_text(encoding="utf-8")
    new = re.sub(r'(DEFAULT_APPLE_TEAM_ID = )"[^"]*"', lambda m: f'{m.group(1)}"{s.apple_team_id}"', text)
    if new != text and not dry_run:
        path.write_text(new, encoding="utf-8")
    return new != text


def store_warnings(s: Settings) -> list[str]:
    """Listing files use the app name as the store title, which both stores cap at 30 characters."""
    if len(s.name) > STORE_NAME_LIMIT:
        return [f"app name is {len(s.name)} characters; store titles allow {STORE_NAME_LIMIT}. "
                "Shorten flutter_app/**/name.txt and title.txt (tool/fastlane/listing_test.rb checks it)."]
    return []
# --- end store release -----------------------------------------------------------


def move_main_activity(root: Path, bundle_id: str, dry_run: bool) -> Path | None:
    kotlin = root / KOTLIN_DIR
    sources = list(kotlin.rglob("MainActivity.kt")) if kotlin.exists() else []
    if not sources:
        return None
    target_dir = kotlin.joinpath(*bundle_id.split("."))
    if sources[0].parent == target_dir or dry_run:
        return target_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    shutil.move(str(sources[0]), target_dir / "MainActivity.kt")
    # remove now-empty package folders left behind
    for d in sorted((p for p in kotlin.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        if not any(d.iterdir()):
            d.rmdir()
    return target_dir


def regenerate_docs(root: Path) -> str:
    if not shutil.which("bee") or not shutil.which("make"):
        return "skipped (install bee: go install github.com/beego/bee/v2@latest, then run `make docs` in backend/)"
    result = subprocess.run(["make", "docs"], cwd=root / "backend", capture_output=True, text=True)
    return "regenerated" if result.returncode == 0 else f"FAILED, run `make docs` in backend/:\n{result.stderr[-800:]}"


def remove_generator(root: Path) -> None:
    for rel in GENERATOR_FILES:
        (root / rel).unlink(missing_ok=True)
    scripts = root / "scripts"
    if scripts.exists() and not any(p for p in scripts.iterdir() if p.name != "__pycache__"):
        shutil.rmtree(scripts)


def already_initialised(root: Path) -> bool:
    go_mod = root / "backend" / "go.mod"
    return go_mod.exists() and TEMPLATE_GO_MODULE not in go_mod.read_text()


# ---------------------------------------------------------------- applying the answers

@dataclass
class Report:
    """What apply_project did (or, in a dry run, would do)."""
    files: int = 0
    google: list[str] = field(default_factory=list)
    landing: list[str] = field(default_factory=list)
    apple: bool = False
    activity: Path | None = None
    theme: ThemeResult = field(default_factory=ThemeResult)
    env_written: list[str] = field(default_factory=list)
    env_kept: list[str] = field(default_factory=list)


def apply_project(root: Path, s: Settings, keys: stripe.StripeKeys, dry_run: bool) -> Report:
    """Run every file edit. One code path serves the plan (dry_run=True) and the real run."""
    report = Report(files=rewrite_files(root, s.replacements(), dry_run))
    report.google = configure_google(root, s, dry_run)
    report.landing = configure_landing(root, s, dry_run)
    report.apple = configure_apple(root, s, dry_run)
    report.activity = move_main_activity(root, s.bundle_id, dry_run)
    report.theme = configure_dark_mode(root, s.dark_mode, dry_run)
    if keys.env():
        report.env_written, report.env_kept = stripe.write_env(root, keys.env(), dry_run)
    return report


def stripe_summary(s: Settings, keys: stripe.StripeKeys, cli: stripe.StripeCli) -> str:
    if s.stripe == "none":
        return ("none: no keys are written.\nThe billing code stays in the project but is inert: dev uses a mock\n"
                "checkout (STRIPE_MOCK_MODE), prod reports billing disabled (503).")
    if s.stripe == "keys":
        return f"keys: test keys ({keys.secret_key}) are written to .env"
    if not cli.available():
        return "sandbox: the Stripe CLI is NOT installed, a real run would fail (https://docs.stripe.com/stripe-cli)"
    command = " ".join(cli.sandbox_args(s.name, s.stripe_email))
    return (f"sandbox: run `{command}`\nkeys go to .env (masked on screen).\n"
            "A new sandbox must be CLAIMED before test payments work.")


def theme_summary(s: Settings, report: Report) -> str:
    base = ("yes: dark.css is kept, the marker comments are removed" if s.dark_mode else
            "no (light only): dark.css and its import are removed, color-scheme meta set to light")
    return "\n".join([base, *(f"warning: {w}" for w in report.theme.warnings)])


def summary_rows(root: Path, s: Settings, keys: stripe.StripeKeys, report: Report, cli: stripe.StripeCli, args: argparse.Namespace) -> list[tuple[str, str]]:
    google = ", ".join(i for i in (s.google_web_client_id, s.google_ios_client_id) if i) or "off (disabled until GOOGLE_CLIENT_IDS is set)"
    return [
        ("App name", s.name), ("Slug", s.slug), ("GitHub owner", s.owner), ("Go module", s.go_module),
        ("Dart package", s.dart_package), ("Bundle id", s.bundle_id), ("Worker", s.worker),
        ("Author", s.author), ("Email", s.email), ("Tagline", s.tagline), ("Site URL", s.site_url),
        ("Google sign-in", google), ("Apple team id", s.apple_team_id or "not set"),
        ("Dark mode", theme_summary(s, report)), ("Stripe billing", stripe_summary(s, keys, cli)),
        ("Files rewritten", f"{report.files}"),
        ("MainActivity.kt", f"-> {report.activity.relative_to(root)}" if report.activity else "not found"),
        ("Swagger docs", "skipped (--skip-docs)" if args.skip_docs else "regenerated with `make docs` (needs bee)"),
        ("This generator", "kept (--keep-generator)" if args.keep_generator else "scripts/, copier.yml and the template CI removed"),
    ]


def provision_stripe(s: Settings, keys: stripe.StripeKeys, cli: stripe.StripeCli, console: Console) -> tuple[stripe.StripeKeys, stripe.Sandbox | None]:
    """The only step with an outside effect; it runs before any file is touched so a failure changes nothing."""
    if s.stripe != "sandbox":
        return keys, None
    console.say("\nCreating the Stripe sandbox (this can take a moment)...")
    sandbox = cli.create_sandbox(s.name, s.stripe_email)
    return sandbox.keys, sandbox


def print_report(console: Console, root: Path, report: Report, dry_run: bool) -> None:
    verb = "Would update" if dry_run else "Updated"
    console.say(f"\n{verb} {report.files} files.")
    if report.google:
        console.say("Sign in with Google pre-configured in: " + ", ".join(report.google))
    if report.landing:
        console.say("Landing page and SEO configured in: " + ", ".join(report.landing))
    if report.apple:
        console.say(f"Apple team id set in {APP_CONFIG}")
    if report.theme.changed:
        console.say(f"Dark mode: {verb.lower()} " + ", ".join(report.theme.changed))
    for w in report.theme.warnings:
        console.say(f"Warning: {w}")
    if report.activity:
        console.say(f"MainActivity.kt -> {report.activity.relative_to(root)}")


def print_stripe_result(console: Console, root: Path, report: Report, sandbox: stripe.Sandbox | None, mode: str) -> None:
    if mode == "none":
        console.say("Stripe: billing is off. Re-run with --stripe sandbox|keys on a fresh copy, or fill in the STRIPE_* "
                    "variables from .env.example (README: Billing).")
        return
    console.say(f".env: wrote {', '.join(report.env_written) or 'nothing'} (mode 600; git-ignored)")
    if report.env_kept:
        console.say(f"Warning: kept the existing non-empty value of {', '.join(report.env_kept)} in .env")
    if not stripe.env_is_ignored(root):
        console.say("Warning: .gitignore does not list .env: do not commit it.")
    if sandbox:
        console.say(f"\nStripe sandbox created ({'in your account' if sandbox.managed else 'claimable'}).")
        if sandbox.claim_url:
            console.say(f"  Claim URL: {sandbox.claim_url}")
        if sandbox.expires:
            console.say(f"  Expires:   {sandbox.expires}")
        if not sandbox.managed:
            console.say("\n  " + stripe.CLAIM_WARNING)
        if not sandbox.keys.publishable_key:
            console.say("  No publishable key was returned; hosted Checkout does not need one.")
    console.say("\n" + stripe.WEBHOOK_HINT)


NEXT_STEPS = (
    "  1. Set JWT_SECRET, WEBAUTHN_RP_ID and WEBAUTHN_RP_ORIGINS for each environment.\n"
    "  2. Add CLOUDFLARE_API_TOKEN / CLOUDFLARE_ACCOUNT_ID secrets and PUBLIC_API_URL / API_BASE_URL variables.\n"
    "  3. Optional: Sign in with Google (disabled until GOOGLE_CLIENT_IDS is set), see README.\n"
    "  4. Replace the placeholder copy and images in backend/conf/landing.json (see README: Customise your landing page).\n"
    "  5. Store release (optional): edit the listing placeholders and see docs/STORES.md (README: ASO).\n"
    "  6. Work through docs/NEW_PROJECT_CHECKLIST.md: brand colours on every page and in the emails, password\n"
    "     manager friendly forms, a real mail provider, monitoring and SEO.\n"
    "  7. Billing (optional): see README: Billing. Production needs live keys set as secrets, never in the repo.\n"
    "  8. git add -A && git commit -m 'chore: initialise project from template'"
)


def already_initialised(root: Path) -> bool:
    go_mod = root / "backend" / "go.mod"
    return go_mod.exists() and TEMPLATE_GO_MODULE not in go_mod.read_text()


def collect_answers(args: argparse.Namespace, console: Console, cli: stripe.StripeCli, interactive: bool) -> wizard.Answers:
    answers = wizard.Wizard(args, console, cli, interactive).run()
    if answers.missing:
        console.say("\nMissing required values for non-interactive mode: " + ", ".join(sorted(set(answers.missing))))
    return answers


def validation_errors(answers: wizard.Answers) -> list[str]:
    errors = answers.settings.validate()
    if answers.settings.stripe == "keys":
        errors += answers.keys.problems()
    return errors


EXIT_ABORTED, EXIT_INVALID, EXIT_STRIPE, EXIT_INTERRUPTED = 1, 2, 3, 130


def main(argv: list[str] | None = None, root: Path = ROOT, ask=prompt, ask_secret=getpass.getpass, out=print,
         cli: stripe.StripeCli | None = None) -> int:
    """`ask`, `ask_secret`, `out` and `cli` are injected so tests run the wizard without a terminal or Stripe."""
    args = parse_args(argv)
    console, cli = Console(ask, ask_secret, out), cli or stripe.StripeCli()
    if already_initialised(root):
        console.say("This project is already initialised (backend/go.mod no longer uses the template module).")
        return EXIT_ABORTED

    applying = False
    try:
        answers = collect_answers(args, console, cli, interactive=not args.yes)
        settings = answers.settings
        errors = validation_errors(answers)
        if errors or answers.missing:
            console.say("\nInvalid settings:\n  " + "\n  ".join(errors or ["see the missing values above"]))
            return EXIT_INVALID

        plan = apply_project(root, settings, answers.keys, dry_run=True)
        console.say("\nSummary: this is what will change\n" + wizard.render_table(summary_rows(root, settings, answers.keys, plan, cli, args)))
        for warning in store_warnings(settings):
            console.say(f"Warning: {warning}")
        if args.dry_run:
            console.say("\nDry run: nothing was changed and no Stripe sandbox was created.")
            return 0
        if not args.yes and not console.yes_no("\nApply these changes?", True):
            console.say("Aborted: nothing was changed.")
            return EXIT_ABORTED

        applying = True
        try:
            keys, sandbox = provision_stripe(settings, answers.keys, cli, console)
        except stripe.StripeSetupError as e:
            console.say(f"\nStripe setup failed: {e}\nNothing in the project was changed. Fix it, or re-run with --stripe none.")
            return EXIT_STRIPE
        report = apply_project(root, settings, keys, dry_run=False)
        print_report(console, root, report, dry_run=False)
        print_stripe_result(console, root, report, sandbox, settings.stripe)
        if not args.skip_docs:
            console.say(f"Swagger docs: {regenerate_docs(root)}")
        if not args.keep_generator:
            remove_generator(root)
        console.say("\nDone. Next steps:\n" + NEXT_STEPS)
        return 0
    except WizardError as e:
        console.say(f"\nError: {e}")
        return EXIT_INVALID
    except (KeyboardInterrupt, EOFError) as e:
        if applying:
            console.say("\nInterrupted while applying: the project may be partly changed. Check `git status` / `git diff`.")
        else:
            reason = " (no input available: use --yes with flags for unattended runs)" if isinstance(e, EOFError) else ""
            console.say(f"\nAborted{reason}: nothing was changed.")
        return EXIT_INTERRUPTED


if __name__ == "__main__":
    sys.exit(main())
