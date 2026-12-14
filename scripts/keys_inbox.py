#!/usr/bin/env python3
"""Move vendor keys from a note you type into, into the server's settings file.

The owner (2026-12-12): "I want a way to seamlessly input keys with your help,
I am the only one using the app anyways". You type each key after its label in
the inbox note; this reads the note, writes the values into .env (the settings
file the server seals into its vault at start), then BLANKS the note so no key
stays in it. It prints only the last four characters of each key, never a value.

The inbox is one line per setting:

    alpaca key: PK...
    alpaca secret: ...
    fmp: ...

Usage:
    scripts/keys_inbox.py                 read the default inbox, write .env, blank the inbox
    scripts/keys_inbox.py --dry-run       show what would change; write nothing
    scripts/keys_inbox.py --inbox PATH    read another file
    scripts/keys_inbox.py --env PATH      write another settings file

The settings file is the main checkout's .env (a worktree has none), found
through git. Nothing here talks to a vendor or to the cloud.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

DEFAULT_INBOX = Path.home() / "Obsidian" / "Vignesh Notes" / "keys inbox.md"

# label in the note -> setting name. Alpaca is a pair: one without the other is refused.
LABELS = {
    "alpaca key": "ALPACA_API_KEY",
    "alpaca secret": "ALPACA_SECRET_KEY",
    "fmp": "FMP_API_KEY",
    "finnhub": "FINNHUB_API_KEY",
    "polygon": "POLYGON_API_KEY",
    "massive": "POLYGON_API_KEY",
    "alpha vantage": "ALPHAVANTAGE_API_KEY",
    "alphavantage": "ALPHAVANTAGE_API_KEY",
    "opencode": "ALPHADESK_AI_API_KEY",
    "opencode go": "ALPHADESK_AI_API_KEY",
    "ai": "ALPHADESK_AI_API_KEY",
    "tavily": "TAVILY_API_KEY",
}
TEMPLATE_LINES = ["alpaca key", "alpaca secret", "fmp", "finnhub", "polygon", "alpha vantage", "opencode", "tavily"]

_LINE = re.compile(r"^(\s*)([A-Za-z][A-Za-z ]*?)\s*:[ \t]*(.*?)\s*$")


def main_checkout() -> Path:
    """The repository's main checkout, where the server runs and .env lives."""
    here = Path(__file__).resolve().parent
    common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                            cwd=here, capture_output=True, text=True, check=True).stdout.strip()
    return Path(common).parent


def clean(value: str) -> str:
    """What was typed, without the quotes or backticks a note adds around it."""
    return value.strip().strip("`'\"").strip()


def parse_inbox(text: str) -> tuple[dict[str, str], list[str]]:
    """The typed values as {SETTING: value}, and the problems found. Never raises
    on a bad value: the caller prints the problems and writes nothing."""
    found: dict[str, str] = {}
    problems: list[str] = []
    for line in text.splitlines():
        m = _LINE.match(line)
        if not m:
            continue
        label = " ".join(m.group(2).lower().split())
        if label not in LABELS:
            continue
        value = clean(m.group(3))
        if not value:
            continue
        name = LABELS[label]
        if re.search(r"\s", value):
            problems.append(f"{label}: the value has a space in it, so it is not one key")
        elif len(value) < 8:
            problems.append(f"{label}: the value is too short to be a key")
        elif name in found and found[name] != value:
            problems.append(f"{label}: two different values are typed for {name}")
        else:
            found[name] = value
    if ("ALPACA_API_KEY" in found) != ("ALPACA_SECRET_KEY" in found):
        problems.append("alpaca: the key and the secret go together; one of them is missing")
    if "ALPACA_API_KEY" in found and not re.fullmatch(r"(PK|AK)[A-Z0-9]{14,30}", found["ALPACA_API_KEY"]):
        problems.append("alpaca key: it should start with PK (paper) or AK (live) and have no other characters")
    return found, problems


def update_env(text: str, values: dict[str, str]) -> tuple[str, dict[str, str]]:
    """The settings text with each value set once: an existing line is replaced
    in place (every copy of it but the first is dropped), a new one is appended.
    Returns the text and {SETTING: 'added' | 'replaced' | 'unchanged'}."""
    out: list[str] = []
    seen: set[str] = set()
    status: dict[str, str] = {}
    for line in text.splitlines():
        m = re.match(r"^(\s*(?:export\s+)?)([A-Z][A-Z0-9_]*)=(.*)$", line)
        if not m or m.group(2) not in values:
            out.append(line)
            continue
        name = m.group(2)
        if name in seen:
            continue                                   # a duplicate line: dropped
        seen.add(name)
        old = clean(m.group(3))
        status[name] = "unchanged" if old == values[name] else "replaced"
        out.append(f"{name}={values[name]}")
    for name, value in values.items():
        if name not in seen:
            out.append(f"{name}={value}")
            status[name] = "added"
    return "\n".join(out) + "\n", status


def blank_inbox(text: str) -> str:
    """The note with every typed value removed and every label kept."""
    out = []
    for line in text.splitlines():
        m = _LINE.match(line)
        if m and " ".join(m.group(2).lower().split()) in LABELS and clean(m.group(3)):
            out.append(f"{m.group(1)}{m.group(2)}:")
        else:
            out.append(line)
    return "\n".join(out) + "\n"


def template() -> str:
    lines = ["# Keys inbox", "",
             "Type each key after its label and save. Then tell the agent, or run",
             "`scripts/keys_inbox.py`: the keys move into the project's settings and",
             "this note is blanked. Never leave a key in here.", ""]
    lines += [f"{label}:" for label in TEMPLATE_LINES]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--inbox", type=Path, default=Path(os.environ.get("KEYS_INBOX") or DEFAULT_INBOX))
    ap.add_argument("--env", type=Path, default=None)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    env_path = args.env or main_checkout() / ".env"

    if not args.inbox.exists():
        if args.dry_run:
            print(f"no inbox at {args.inbox}")
            return 1
        args.inbox.parent.mkdir(parents=True, exist_ok=True)
        args.inbox.write_text(template())
        print(f"made the inbox: {args.inbox}\nType the keys after their labels, save, and run this again.")
        return 0

    values, problems = parse_inbox(args.inbox.read_text())
    if problems:
        print("nothing written:")
        for p in problems:
            print(" -", p)
        return 1
    if not values:
        print(f"nothing typed in {args.inbox}")
        return 0

    old = env_path.read_text() if env_path.exists() else ""
    new, status = update_env(old, values)
    for name in sorted(values):
        print(f"  {name}: {status[name]}  (····{values[name][-4:]})")
    if args.dry_run:
        print("dry run: nothing written")
        return 0
    mode = env_path.stat().st_mode & 0o777 if env_path.exists() else 0o600
    env_path.write_text(new)
    env_path.chmod(mode)
    args.inbox.write_text(blank_inbox(args.inbox.read_text()))
    print(f"written to {env_path}; the inbox is blank again.\nRestart the server to seal them: the settings win at the next start.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
