"""Pure model behind init_project.py: template constants, naming rules, validators and Settings.

No I/O lives here, so the wizard, the Stripe/theme helpers and the tests can all share it. Standard library only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, fields

# Values baked into the template. Order of TEMPLATE_* use in replacements() matters:
# longer, more specific strings are replaced before the shorter ones they contain.
TEMPLATE_OWNER = "lingster"
TEMPLATE_SLUG = "go-rest-template"
TEMPLATE_GO_MODULE = f"github.com/{TEMPLATE_OWNER}/{TEMPLATE_SLUG}/backend"
TEMPLATE_DART_PACKAGE = "saas_app"
TEMPLATE_ANDROID_ID = "com.example.saas_app"
TEMPLATE_IOS_ID = "com.example.saasApp"
TEMPLATE_WORKER = "saas-webapp"
TEMPLATE_NAMES = ("Go REST Template", "SaaS Starter")
TEMPLATE_AUTHOR = "Ling LI"
TEMPLATE_EMAIL = "ling@aidraw.ai"

DIGIT_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]


# ---------------------------------------------------------------- naming rules

def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _lead_digit_to_word(slug: str) -> str:
    """'6-pack-app' -> 'six-pack-app' (identifiers can't start with a digit)."""
    m = re.match(r"(\d)(.*)", slug)
    return f"{DIGIT_WORDS[int(m.group(1))]}{m.group(2)}" if m else slug


def default_dart_package(slug: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", _lead_digit_to_word(slug)).strip("_")


def default_bundle_id(owner: str, slug: str) -> str:
    org = re.sub(r"[^a-z0-9]", "", _lead_digit_to_word(owner.lower())) or "example"
    app = re.sub(r"[^a-z0-9]", "", _lead_digit_to_word(slug)) or "app"
    return f"com.{org}.{app}"


def default_worker(slug: str) -> str:
    return slugify(_lead_digit_to_word(slug))


DEFAULT_TAGLINE = "Your app's one-line pitch"
DEFAULT_SITE_URL = "https://example.com"

GOOGLE_CLIENT_ID_RE = r"^[0-9A-Za-z._-]+\.apps\.googleusercontent\.com$"

VALIDATORS = {
    "slug": (r"^[a-z0-9][a-z0-9-]*$", "lowercase letters, digits and dashes"),
    "owner": (r"^[A-Za-z0-9][A-Za-z0-9-]*$", "a GitHub user or organisation name"),
    "go_module": (r"^[a-z0-9.\-]+(/[A-Za-z0-9._\-]+)+$", "a Go module path, e.g. github.com/you/app/backend"),
    "dart_package": (r"^[a-z][a-z0-9_]*$", "lowercase, start with a letter, letters/digits/underscores"),
    "bundle_id": (r"^[a-z][a-z0-9]*(\.[a-z][a-z0-9]*){2,}$", "reverse-DNS, each part starts with a letter, e.g. com.acme.app"),
    "worker": (r"^[a-z0-9][a-z0-9-]{0,62}$", "lowercase letters, digits and dashes"),
    "email": (r"^[^@\s]+@[^@\s]+\.[^@\s]+$", "an email address"),
    "google_web_client_id": (GOOGLE_CLIENT_ID_RE, "a Google OAuth client id ending in .apps.googleusercontent.com"),
    "google_ios_client_id": (GOOGLE_CLIENT_ID_RE, "a Google OAuth client id ending in .apps.googleusercontent.com"),
    "tagline": (r"^[^\r\n]{1,100}$", "one line, up to 100 characters"),
    "site_url": (r"^https://[^/\s?#]+(/[^\s?#]*)?$", "an https URL such as https://example.com"),
}
# --- store release (apple_team_id) ---
VALIDATORS["apple_team_id"] = (r"^[A-Z0-9]{10}$", "a 10-character Apple developer team id, e.g. ABCDE12345")
# --- end store release ---
STRIPE_CHOICES = ("none", "sandbox", "keys")
VALIDATORS["stripe"] = (r"^(" + "|".join(STRIPE_CHOICES) + r")$", "one of: " + ", ".join(STRIPE_CHOICES))
VALIDATORS["stripe_email"] = VALIDATORS["email"]
OPTIONAL = {"google_web_client_id", "google_ios_client_id", "apple_team_id", "stripe_email"}


@dataclass
class Settings:
    name: str
    slug: str
    owner: str
    go_module: str
    dart_package: str
    bundle_id: str
    worker: str
    author: str
    email: str
    # Optional "Sign in with Google" client IDs (public identifiers, not secrets). Empty = leave disabled.
    google_web_client_id: str = ""
    google_ios_client_id: str = ""
    # Landing page (backend/conf/landing.json) and webapp SEO constants.
    tagline: str = DEFAULT_TAGLINE
    site_url: str = DEFAULT_SITE_URL
    # Optional Apple developer team id for the iOS store build (also settable later via the APPLE_TEAM_ID repo variable).
    apple_team_id: str = ""
    # Does the webapp ship its dark theme? False (the default) = light only (see init_theme.py).
    dark_mode: bool = False
    # Optional Stripe billing: one of STRIPE_CHOICES. Secrets live in init_stripe.StripeKeys, never here.
    stripe: str = "none"
    # Email used to claim a Stripe sandbox created without a logged-in Stripe CLI.
    stripe_email: str = ""

    def validate(self) -> list[str]:
        errors = []
        for f in fields(self):
            value = getattr(self, f.name)
            if not isinstance(value, str):
                continue  # feature toggles are validated by the CLI/wizard types
            flag = "--" + f.name.replace("_", "-")
            if f.name in OPTIONAL and not value.strip():
                continue
            if not value.strip():
                errors.append(f"{flag} must not be empty")
            elif f.name in VALIDATORS and not re.match(VALIDATORS[f.name][0], value):
                errors.append(f"{flag} '{value}' is invalid: {VALIDATORS[f.name][1]}")
        return errors

    def replacements(self) -> list[tuple[str, str]]:
        pairs = [
            (TEMPLATE_GO_MODULE, self.go_module),
            (f"{TEMPLATE_OWNER}/{TEMPLATE_SLUG}", f"{self.owner}/{self.slug}"),
            (TEMPLATE_SLUG, self.slug),
            *[(n, self.name) for n in TEMPLATE_NAMES],
            (TEMPLATE_WORKER, self.worker),
            (TEMPLATE_ANDROID_ID, self.bundle_id),
            (TEMPLATE_IOS_ID, self.bundle_id),
            (TEMPLATE_DART_PACKAGE, self.dart_package),
            (TEMPLATE_AUTHOR, self.author),
            (TEMPLATE_EMAIL, self.email),
        ]
        return [(old, new) for old, new in pairs if old != new]



# ---------------------------------------------------------------- text helpers

def set_assignment(text: str, key: str, value: str) -> str:
    """Set `KEY=...` / `KEY = ...` (env files and xcconfig) keeping the original separator."""
    def repl(m: re.Match) -> str:
        return m.group(1) + (" " if m.group(1).endswith(" =") else "") + value

    return re.sub(rf"^({re.escape(key)}[ \t]*=)[ \t]*.*$", repl, text, flags=re.M)


def upsert_assignment(text: str, key: str, value: str) -> str:
    """Like set_assignment, but appends `KEY=value` when the file has no such line."""
    if re.search(rf"^{re.escape(key)}[ \t]*=", text, flags=re.M):
        return set_assignment(text, key, value)
    return text.rstrip("\n") + f"\n{key}={value}\n"
