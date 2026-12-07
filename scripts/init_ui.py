"""Terminal I/O for the init wizard: masked output and validated prompts.

Everything the wizard shows goes through Console.say, which masks secrets, so no code path can print a
Stripe key by accident. Input goes through injectable callables, so tests drive the wizard with scripted
answers and never touch a terminal. Standard library only.
"""

from __future__ import annotations

import getpass
import re
from dataclasses import dataclass
from typing import Any, Callable

# sk_test_..., rk_live_..., rkcs_test_..., pk_test_... and webhook signing secrets (whsec_...).
SECRET_TOKEN_RE = re.compile(r"\b((?:[a-z]{2,6}_(?:test|live)|whsec)_)([A-Za-z0-9]+)")
MASK_KEEP = 4


def mask_secrets(text: str) -> str:
    """'sk_test_51AbCdEf...WxYz' -> 'sk_test_…WxYz' (prefix and last 4 characters only)."""
    def repl(m: re.Match) -> str:
        prefix, rest = m.groups()
        return f"{prefix}…{rest[-MASK_KEEP:]}" if len(rest) > 2 * MASK_KEEP else f"{prefix}…"

    return SECRET_TOKEN_RE.sub(repl, text)


def prompt(label: str, default: str) -> str:
    """Default `ask`: 'Label [default]: ' (no brackets when there is no default)."""
    return input(f"{label} [{default}]: " if default else f"{label}: ").strip()


class WizardError(Exception):
    """The user (or a script) kept giving unusable answers."""


@dataclass(frozen=True)
class Option:
    value: str
    help: str


AGAIN = object()  # returned by a reader to ask the question again

Check = Callable[[str], "str | None"]  # returns an error message, or None when the value is fine

YES = {"y", "yes", "true", "1", "on"}
NO = {"n", "no", "false", "0", "off"}


def parse_yes_no(text: str) -> bool | None:
    t = text.strip().lower()
    return True if t in YES else False if t in NO else None


class Console:
    MAX_ATTEMPTS = 20  # a closed pipe or a script of bad answers must not loop forever

    def __init__(self, ask: Callable[[str, str], str] = prompt,
                 ask_secret: Callable[[str], str] = getpass.getpass, out: Callable[[str], None] = print):
        self._ask, self._ask_secret, self._out = ask, ask_secret, out

    def say(self, text: str = "") -> None:
        self._out(mask_secrets(text))

    def _retry(self, read: Callable[[], Any], what: str) -> Any:
        """Call `read` until it returns something other than AGAIN."""
        for _ in range(self.MAX_ATTEMPTS):
            value = read()
            if value is not AGAIN:
                return value
        raise WizardError(f"too many invalid answers for {what}")

    def text(self, label: str, default: str = "", check: Check | None = None) -> str:
        """Free text; Enter takes the default. A failing `check` explains itself and asks again."""
        def read():
            value = (self._ask(label, default) or default).strip()
            problem = check(value) if check else None
            if problem:
                self.say(f"  ! {problem}")
                return AGAIN
            return value

        return self._retry(read, label)

    def secret(self, label: str, check: Check | None = None) -> str:
        """Hidden input (never echoed, never written to the transcript)."""
        def read():
            value = self._ask_secret(f"{label} (input hidden): ").strip()
            problem = check(value) if check else None
            if problem:
                self.say(f"  ! {problem}")
                return AGAIN
            return value

        return self._retry(read, label)

    def yes_no(self, question: str, default: bool = False) -> bool:
        hint = "[Y/n]" if default else "[y/N]"

        def read():
            answer = self._ask(f"{question} {hint}", "").strip()
            if not answer:
                return default
            parsed = parse_yes_no(answer)
            if parsed is None:
                self.say("  ! please answer y or n")
                return AGAIN
            return parsed

        return self._retry(read, question)

    def choose(self, question: str, options: list[Option], default: str) -> str:
        """Numbered menu; accepts the number or the option name. Returns the option value."""
        self.say(question)
        for i, opt in enumerate(options, 1):
            self.say(f"    {i}) {opt.value:<8} {opt.help}")
        default_no = next(i for i, o in enumerate(options, 1) if o.value == default)

        def read():
            answer = self._ask(f"  Choose 1-{len(options)}", str(default_no)).strip().lower() or str(default_no)
            for i, opt in enumerate(options, 1):
                if answer in (str(i), opt.value):
                    return opt.value
            self.say(f"  ! enter a number from 1 to {len(options)}")
            return AGAIN

        return self._retry(read, question)
