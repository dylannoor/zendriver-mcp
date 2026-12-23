"""use_default_browser_cookies: nothing is read before the user says yes."""

from __future__ import annotations

import json
import math
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from src import browser_cookies
from src.errors import BrowserNotStartedError, ZendriverMCPError
from src.tools import mcp
from src.tools.cookies import ALLOW_BROWSER_COOKIES_ENV, CookieTools

ZEN = next(b for b in browser_cookies.BROWSERS if b.name == "Zen")
STORE = Path("/profiles/zen/cookies.sqlite")


def _cookie(name: str, domain: str = "github.com", **over: Any) -> browser_cookies.BrowserCookie:
    fields: dict[str, Any] = {
        "name": name,
        "value": f"value-of-{name}",
        "domain": domain,
        "path": "/",
        "secure": True,
        "http_only": True,
        "same_site": "Lax",
        "expires": 2_000_000_000.0,
    }
    fields.update(over)
    return browser_cookies.BrowserCookie(**fields)


class _Harness:
    """A CookieTools wired to a fake browser, a fake profile and a fake MCP client."""

    def __init__(self, stub_mcp: Any, monkeypatch: pytest.MonkeyPatch, home: Path) -> None:
        monkeypatch.setenv("HOME", str(home))  # where standing consent is remembered
        self.consent_file = home / ".zendriver-mcp" / "cookie-consent.json"
        self.tools = CookieTools(stub_mcp)
        self.set_all = AsyncMock()
        self.tools.session._browser = SimpleNamespace(cookies=SimpleNamespace(set_all=self.set_all))  # type: ignore[assignment]
        self.read = MagicMock(return_value=[_cookie("sid"), _cookie("pref")])
        monkeypatch.setattr(browser_cookies, "default_browser", lambda: ZEN)
        monkeypatch.setattr(browser_cookies, "locate_cookie_store", lambda _b: STORE)
        monkeypatch.setattr(browser_cookies, "read_cookies", self.read)
        monkeypatch.delenv(ALLOW_BROWSER_COOKIES_ENV, raising=False)
        self.can_elicit = True
        self.elicit = AsyncMock(side_effect=self._answer_form)
        self.answer("accept", True)
        self.ctx: Any = SimpleNamespace(
            session=SimpleNamespace(check_client_capability=lambda _cap: self.can_elicit),
            elicit=self.elicit,
        )

    def answer(self, action: str, allow: bool | None, always: bool = False) -> None:
        """Set how the user answers from here on; ``always`` ticks the box when offered."""
        self._action = action
        self._fields = {"allow": allow, "always_allow": always}

    async def _answer_form(self, *, message: str, schema: Any) -> SimpleNamespace:
        accepted = self._action == "accept"
        return SimpleNamespace(
            action=self._action, data=schema(**self._fields) if accepted else None
        )

    async def run(self, domains: list[str] | None = None) -> dict[str, Any]:
        return await self.tools.use_default_browser_cookies(self.ctx, domains)


@pytest.fixture
def h(stub_mcp: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> _Harness:
    return _Harness(stub_mcp, monkeypatch, tmp_path)


async def test_accept_copies_the_cookies_into_the_automation_browser(h: _Harness) -> None:
    out = await h.run(["GitHub.com"])

    h.read.assert_called_once_with(ZEN, STORE, ["github.com"])
    (params,) = h.set_all.await_args.args
    assert [p.to_json() for p in params] == [
        {
            "name": name,
            "value": f"value-of-{name}",
            "domain": "github.com",
            "path": "/",
            "secure": True,
            "httpOnly": True,
            "sameSite": "Lax",
            "expires": 2_000_000_000.0,
        }
        for name in ("sid", "pref")
    ]
    assert out["summary"] == "Copied 2 cookie(s) from Zen for github.com"
    assert out["data"] == {"browser": "Zen", "sites": 1, "top": {"github.com": 2}}
    assert "value-of" not in repr(out)  # the agent gets counts, never values


async def test_the_prompt_names_the_browser_and_the_sites(h: _Harness) -> None:
    await h.run(["github.com", "https://gitlab.com/x"])
    message = h.elicit.await_args.kwargs["message"]
    assert "your Zen cookies for github.com, gitlab.com" in message


async def test_without_domains_the_prompt_says_all_sites(h: _Harness) -> None:
    out = await h.run()
    assert "your Zen cookies for ALL sites" in h.elicit.await_args.kwargs["message"]
    h.read.assert_called_once_with(ZEN, STORE, [])
    assert out["summary"].endswith("for ALL sites")


@pytest.mark.parametrize(
    ("action", "allow"),
    [("decline", None), ("cancel", None), ("accept", False)],
)
async def test_anything_but_an_explicit_yes_reads_nothing(
    h: _Harness, action: str, allow: bool | None
) -> None:
    h.answer(action, allow)
    out = await h.run(["github.com"])

    h.read.assert_not_called()
    h.set_all.assert_not_called()
    assert out == {"summary": "The user did not allow copying Zen cookies. Do not ask again."}


async def test_client_that_cannot_ask_is_refused(h: _Harness) -> None:
    h.can_elicit = False
    with pytest.raises(ZendriverMCPError, match=ALLOW_BROWSER_COOKIES_ENV):
        await h.run(["github.com"])
    h.elicit.assert_not_called()
    h.read.assert_not_called()
    h.set_all.assert_not_called()


async def test_env_opt_in_stands_in_for_a_client_that_cannot_ask(
    h: _Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    h.can_elicit = False
    monkeypatch.setenv(ALLOW_BROWSER_COOKIES_ENV, "1")
    out = await h.run(["github.com"])
    h.elicit.assert_not_called()
    assert out["summary"].startswith("Copied 2 cookie(s)")


@pytest.mark.parametrize("value", ["0", "", "true", "yes"])
async def test_env_opt_in_is_exactly_1(
    h: _Harness, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    h.can_elicit = False
    monkeypatch.setenv(ALLOW_BROWSER_COOKIES_ENV, value)
    with pytest.raises(ZendriverMCPError):
        await h.run(["github.com"])
    h.read.assert_not_called()


async def test_env_opt_in_does_not_silence_a_client_that_can_ask(
    h: _Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(ALLOW_BROWSER_COOKIES_ENV, "1")
    h.answer("decline", None)
    await h.run(["github.com"])
    h.elicit.assert_awaited_once()
    h.read.assert_not_called()


async def test_browser_not_started_fails_before_the_user_is_asked(h: _Harness) -> None:
    h.tools.session._browser = None
    with pytest.raises(BrowserNotStartedError):
        await h.run(["github.com"])
    h.elicit.assert_not_called()


async def test_unusable_domains_fail_before_the_user_is_asked(h: _Harness) -> None:
    # falling through to "ALL sites" here would widen what the agent asked for
    with pytest.raises(ZendriverMCPError, match="No usable domain"):
        await h.run(["  ", "."])
    h.elicit.assert_not_called()
    h.read.assert_not_called()


async def test_no_matching_cookies_copies_nothing(h: _Harness) -> None:
    h.read.return_value = []
    out = await h.run(["github.com"])
    h.set_all.assert_not_called()
    assert out == {"summary": "Zen holds no valid cookies for github.com; nothing copied."}


async def test_one_rejected_cookie_does_not_lose_the_rest(h: _Harness) -> None:
    h.read.return_value = [_cookie("good"), _cookie("bad"), _cookie("fine")]

    async def set_all(params: list[Any]) -> None:
        if len(params) > 1 or params[0].name == "bad":
            raise RuntimeError("Invalid cookie fields")

    h.set_all.side_effect = set_all
    out = await h.run(["github.com"])

    singles = [call.args[0][0].name for call in h.set_all.await_args_list[1:]]
    assert singles == ["good", "bad", "fine"]
    assert out["summary"] == "Copied 2 cookie(s) from Zen for github.com (1 rejected by Chrome)"


async def test_a_browser_that_takes_no_cookie_at_all_is_an_error(h: _Harness) -> None:
    """The browser can die while the prompt is open; that is not Chrome being picky."""
    h.set_all.side_effect = RuntimeError("no close frame received or sent")
    with pytest.raises(ZendriverMCPError, match="no close frame received or sent"):
        await h.run(["github.com"])


async def test_session_cookie_and_unspecified_same_site_are_left_out_of_the_cdp_call(
    h: _Harness,
) -> None:
    h.read.return_value = [_cookie("s", expires=None, same_site=None)]
    await h.run(["github.com"])
    (params,) = h.set_all.await_args.args
    assert params[0].to_json() == {
        "name": "s",
        "value": "value-of-s",
        "domain": "github.com",
        "path": "/",
        "secure": True,
        "httpOnly": True,
    }


async def test_registered_tool_hides_the_context_and_waits_for_the_user() -> None:
    tool = mcp._tool_manager.get_tool("use_default_browser_cookies")
    assert tool is not None
    assert tool.context_kwarg == "ctx"  # FastMCP injects it
    assert set(tool.parameters["properties"]) == {"domains"}  # and clients never see it
    assert tool.fn.__zendriver_timeout__ == math.inf  # waits as long as the user takes


async def _always_allow(h: _Harness, *domains: str) -> None:
    """Have the user tick "always allow" for ``domains``, then forget the calls."""
    h.answer("accept", True, always=True)
    await h.run(list(domains))
    h.elicit.reset_mock()
    h.read.reset_mock()
    h.answer("decline", None)


@pytest.mark.parametrize("again", [["github.com"], ["gist.github.com"], ["gitlab.com"]])
async def test_always_allowed_sites_are_copied_without_asking(
    h: _Harness, again: list[str]
) -> None:
    await _always_allow(h, "github.com", "gitlab.com")
    out = await h.run(again)
    h.elicit.assert_not_called()
    h.read.assert_called_once_with(ZEN, STORE, again)
    assert out["summary"].startswith("Copied 2 cookie(s)")


@pytest.mark.parametrize(
    "domains",
    [
        ["example.com"],
        ["gist.github.com", "example.com"],  # one covered site does not cover the rest
        ["github.com"],  # wider than the remembered subdomain
        ["evilgist.github.com"],
        None,
    ],
)
async def test_sites_the_user_did_not_always_allow_still_ask(
    h: _Harness, domains: list[str] | None
) -> None:
    await _always_allow(h, "gist.github.com")
    await h.run(domains)
    h.elicit.assert_awaited_once()
    h.read.assert_not_called()


async def test_always_allow_adds_to_what_was_remembered(h: _Harness) -> None:
    await _always_allow(h, "github.com")
    await _always_allow(h, "gitlab.com")
    await h.run(["github.com", "gitlab.com"])
    h.elicit.assert_not_called()


async def test_always_allow_is_per_browser(h: _Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    await _always_allow(h, "github.com")
    arc = next(b for b in browser_cookies.BROWSERS if b.name == "Arc")
    monkeypatch.setattr(browser_cookies, "default_browser", lambda: arc)
    await h.run(["github.com"])
    h.elicit.assert_awaited_once()


@pytest.mark.parametrize(
    ("action", "allow", "always"),
    [("accept", True, False), ("accept", False, True), ("decline", None, True)],
)
async def test_nothing_is_remembered_without_both_yes_and_always(
    h: _Harness, action: str, allow: bool | None, always: bool
) -> None:
    h.answer(action, allow, always)
    await h.run(["github.com"])
    assert not h.consent_file.exists()


@pytest.mark.parametrize(
    ("domains", "offered"),
    [(["github.com"], True), (None, False), (["com"], False), (["github.com", "com"], False)],
)
async def test_always_allow_is_only_offered_for_named_sites(
    h: _Harness, domains: list[str] | None, offered: bool
) -> None:
    await h.run(domains)
    schema = h.elicit.await_args.kwargs["schema"]
    assert ("always_allow" in schema.model_fields) is offered
    assert schema(allow=True).allow is True  # leaving the box alone is a valid answer


async def test_consent_file_is_private_and_removing_it_revokes(h: _Harness) -> None:
    await _always_allow(h, "github.com")
    assert json.loads(h.consent_file.read_text()) == {"Zen": ["github.com"]}
    assert h.consent_file.stat().st_mode & 0o077 == 0
    h.consent_file.unlink()
    await h.run(["github.com"])
    h.elicit.assert_awaited_once()


@pytest.mark.parametrize(
    "content", ["", "not json", "[]", '{"Zen": "github.com"}', '{"Zen": [""]}', '{"Zen": [1]}']
)
async def test_unusable_consent_file_means_ask(h: _Harness, content: str) -> None:
    h.consent_file.parent.mkdir()
    h.consent_file.write_text(content)
    h.answer("decline", None)
    await h.run(["github.com"])
    h.elicit.assert_awaited_once()
    h.read.assert_not_called()


async def test_failing_to_remember_still_copies_and_says_so(h: _Harness) -> None:
    h.consent_file.parent.write_text("a file where the directory should be")
    h.answer("accept", True, always=True)
    out = await h.run(["github.com"])
    h.set_all.assert_awaited_once()
    assert "could not be remembered" in out["summary"]


async def test_always_allow_also_serves_a_client_that_cannot_ask(h: _Harness) -> None:
    await _always_allow(h, "github.com")
    h.can_elicit = False
    await h.run(["github.com"])
    h.read.assert_called_once()
