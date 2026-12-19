"""The sites whose cookies the user always allows copying, per browser.

Stored as ``{"Zen": ["github.com"]}``. A site covers its subdomains, like
the copy itself does. Deleting the file, or a line in it, revokes.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from src.artifacts import state_dir
from src.browser_cookies import is_wanted


def consent_path() -> Path:
    return state_dir() / "cookie-consent.json"


def _load() -> dict[str, list[str]]:
    """Read the file; anything that is not clearly a grant counts as none."""
    try:
        raw = json.loads(consent_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {
        browser: [s for s in sites if isinstance(s, str) and s]
        for browser, sites in raw.items()
        if isinstance(sites, list)
    }


def can_remember(domains: list[str]) -> bool:
    """Only named sites: never "ALL sites", nor a whole TLD such as ``com``."""
    # ponytail: "co.uk" passes; needs a public suffix list if that ever matters.
    return bool(domains) and all("." in d for d in domains)


def is_always_allowed(browser: str, domains: list[str]) -> bool:
    """True when the user always allows every one of ``domains`` for ``browser``."""
    allowed = _load().get(browser, [])
    # is_wanted() reads an empty list as "everything", so rule that out first.
    return bool(allowed) and bool(domains) and all(is_wanted(d, allowed) for d in domains)


def remember(browser: str, domains: list[str]) -> None:
    """Add ``domains`` to what the user always allows for ``browser``."""
    consent = _load()
    consent[browser] = sorted({*consent.get(browser, []), *domains})
    path = consent_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Write aside and swap, so another server never reads half a file.
    fd, tmp = tempfile.mkstemp(dir=path.parent)  # mkstemp makes it 0600
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(consent, f, indent=2)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise
