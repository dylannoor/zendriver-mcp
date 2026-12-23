# Browser session management for Zendriver MCP server.
# Includes CDP event listeners for network and console logging.

# Side-effect import: patches zendriver Transaction.__call__. Must run
# before any CDP round-trip happens, otherwise any future Chrome enum
# addition will silently hang the Listener task.
# ruff: isort: off
from src import compat  # noqa: F401, I001

# ruff: isort: on
import logging
from collections.abc import Callable
from datetime import datetime
from typing import Any

import zendriver as zd
from zendriver import cdp

from src.errors import BrowserNotStartedError, PageNotLoadedError

logger = logging.getLogger(__name__)

# A reset callback is invoked on every stop_browser and again at start to
# clear any session-bound state a tool was holding (interception handlers,
# accessibility uid tables, trace buffers, screencast handles, ...).
ResetCallback = Callable[[], None]


BACKGROUND_FLAGS = (
    "--disable-background-timer-throttling",
    "--disable-renderer-backgrounding",
    "--disable-backgrounding-occluded-windows",
)


class BrowserSession:
    """Singleton class to manage browser session across all tool calls."""

    default_browser_path: str | None = None
    _instance: "BrowserSession | None" = None
    _browser: zd.Browser | None = None
    _page: zd.Tab | None = None
    _tabs: dict[str, zd.Tab] = {}
    _tab_counter: int = 0
    _network_logs: list[dict[str, Any]] = []
    _console_logs: list[dict[str, Any]] = []
    _pending_requests: dict[str, dict[str, Any]] = {}
    _cdp_enabled_tabs: dict[int, bool] = {}  # Track tabs with CDP listeners
    _reset_callbacks: list[ResetCallback] = []
    _recording: bool = False
    _recorded_actions: list[dict[str, Any]] = []

    def __new__(cls) -> "BrowserSession":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._tabs = {}
            cls._network_logs = []
            cls._console_logs = []
            cls._pending_requests = {}
            cls._cdp_enabled_tabs = {}
            cls._reset_callbacks = []
            cls._recording = False
            cls._recorded_actions = []
        return cls._instance

    def register_reset_callback(self, callback: ResetCallback) -> None:
        """Register a zero-arg callback that clears a tool's session state.

        Called once during ``stop_browser`` so the next session starts
        clean. Tools should register from their ``__init__``.
        """
        if callback not in self._reset_callbacks:
            self._reset_callbacks.append(callback)

    def _run_reset_callbacks(self) -> None:
        for cb in self._reset_callbacks:
            try:
                cb()
            except Exception:  # noqa: BLE001 - one bad tool shouldn't block the rest
                logger.exception("reset callback failed: %r", cb)

    @classmethod
    def get_instance(cls) -> "BrowserSession":
        """Get the singleton instance."""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @property
    def browser(self) -> zd.Browser:
        """Get the browser instance."""
        if self._browser is None:
            raise BrowserNotStartedError()
        return self._browser

    @property
    def page(self) -> zd.Tab:
        """Get the current page/tab."""
        if self._page is None:
            raise PageNotLoadedError()
        return self._page

    @page.setter
    def page(self, value: zd.Tab) -> None:
        """Set the current page/tab."""
        self._page = value

    def is_browser_started(self) -> bool:
        """Check if browser is started."""
        return self._browser is not None

    def has_page(self) -> bool:
        """Check if a page is loaded."""
        return self._page is not None

    async def start(
        self,
        headless: bool = False,
        user_data_dir: str | None = None,
        proxy: str | None = None,
        browser_args: list[str] | None = None,
        browser_executable_path: str | None = None,
    ) -> zd.Browser:
        """Start the browser with configuration."""
        if self._browser is None:
            # A headless tab counts as hidden, so Chrome throttles its timers and parks its
            # renderer; a React app then stops hydrating halfway and the page stays blank.
            args = [*BACKGROUND_FLAGS, *(browser_args or [])]

            if proxy:
                args.append(f"--proxy-server={proxy}")

            exe = browser_executable_path or self.default_browser_path
            self._browser = await zd.start(
                headless=headless,
                user_data_dir=user_data_dir,
                browser_args=args if args else None,
                browser_executable_path=exe,
            )

            # Clear state on new session
            self._network_logs = []
            self._console_logs = []
            self._pending_requests = {}
            self._tabs = {}
            self._tab_counter = 0

        return self._browser

    async def stop(self) -> None:
        """Stop the browser and clean up."""
        if self._browser is not None:
            try:
                await self._browser.stop()
            finally:
                self._browser = None
                self._page = None
                self._tabs = {}
                self._network_logs = []
                self._console_logs = []
                self._pending_requests = {}
                self._cdp_enabled_tabs = {}
                self._run_reset_callbacks()

    async def _setup_cdp_listeners(self, tab: zd.Tab) -> None:
        """Prepare a tab for use: network and console logging, and focus emulation."""
        tab_id = id(tab)
        if self._cdp_enabled_tabs.get(tab_id):
            return  # Already set up

        try:
            # Without this a tab in the background counts as hidden and stops
            # rendering, and we never raise one: that steals the user's focus.
            await tab.send(cdp.emulation.set_focus_emulation_enabled(True))

            # Enable Network domain
            await tab.send(cdp.network.enable())

            # Enable Runtime domain for console
            await tab.send(cdp.runtime.enable())

            # Add event handlers
            tab.add_handler(cdp.network.RequestWillBeSent, self._on_request_sent)
            tab.add_handler(cdp.network.ResponseReceived, self._on_response_received)
            tab.add_handler(cdp.network.LoadingFailed, self._on_loading_failed)
            tab.add_handler(cdp.runtime.ConsoleAPICalled, self._on_console_api)

            # Mark tab as CDP-enabled
            self._cdp_enabled_tabs[tab_id] = True
        except Exception:
            # CDP not available or failed, continue without logging
            pass

    async def _on_request_sent(self, event: cdp.network.RequestWillBeSent) -> None:
        """Handle outgoing network requests."""
        request_id = str(event.request_id)
        self._pending_requests[request_id] = {
            "url": event.request.url,
            "method": event.request.method,
            "timestamp": datetime.now().isoformat(),
            "type": str(event.type_) if event.type_ else "unknown",
        }

    async def _on_response_received(self, event: cdp.network.ResponseReceived) -> None:
        """Handle network responses."""
        request_id = str(event.request_id)
        pending = self._pending_requests.pop(request_id, {})

        log_entry = {
            "url": event.response.url,
            "method": pending.get("method", "GET"),
            "status": event.response.status,
            "status_text": event.response.status_text,
            "type": str(event.type_) if event.type_ else pending.get("type", "unknown"),
            "mime_type": event.response.mime_type,
            "timestamp": datetime.now().isoformat(),
            # Lets get_network_response_body fetch the body afterwards.
            "_request_id": event.request_id,
        }

        self._network_logs.append(log_entry)

        # Keep only last 1000 entries
        if len(self._network_logs) > 1000:
            self._network_logs = self._network_logs[-1000:]

    async def _on_loading_failed(self, event: cdp.network.LoadingFailed) -> None:
        """Handle failed network requests."""
        request_id = str(event.request_id)
        pending = self._pending_requests.pop(request_id, {})

        if pending:
            log_entry = {
                "url": pending.get("url", "unknown"),
                "method": pending.get("method", "GET"),
                "status": 0,
                "status_text": f"FAILED: {event.error_text}",
                "type": pending.get("type", "unknown"),
                "timestamp": datetime.now().isoformat(),
            }
            self._network_logs.append(log_entry)

    async def _on_console_api(self, event: cdp.runtime.ConsoleAPICalled) -> None:
        """Handle console API calls."""
        args_text = []
        for arg in event.args:
            if arg.value is not None:
                args_text.append(str(arg.value))
            elif arg.preview and arg.preview.properties:
                # serialize object properties for better display
                props = {p.name: p.value for p in arg.preview.properties if p.value}
                args_text.append(str(props) if props else arg.description or str(arg.type_))
            elif arg.description:
                args_text.append(arg.description)
            else:
                args_text.append(str(arg.type_))

        log_entry = {
            "type": str(event.type_),
            "text": " ".join(args_text),
            "timestamp": datetime.now().isoformat(),
        }

        self._console_logs.append(log_entry)

        # Keep only last 500 entries
        if len(self._console_logs) > 500:
            self._console_logs = self._console_logs[-500:]

    async def _open_background_tab(self) -> zd.Tab:
        """Open a blank tab. ``browser.get(new_tab=True)`` would raise the window."""
        browser = self.browser
        if browser.connection is None:
            raise BrowserNotStartedError()
        target_id = await browser.connection.send(
            cdp.target.create_target("about:blank", background=True)
        )
        await browser.update_targets()
        return next(tab for tab in browser.tabs if tab.target_id == target_id)

    async def navigate(self, url: str, new_tab: bool = False) -> zd.Tab:
        """Navigate to a URL."""
        browser = self.browser
        if new_tab or self._page is None:
            # Open the tab blank and attach the listeners before loading
            # ``url``, otherwise the page's own requests (document, first
            # API calls) never reach the network log.
            self._page = (
                await self._open_background_tab() if new_tab else await browser.get("about:blank")
            )
            # Track the tab
            self._tab_counter += 1
            tab_id = f"tab_{self._tab_counter}"
            self._tabs[tab_id] = self._page
        if not self._cdp_enabled_tabs.get(id(self._page)):
            await self._setup_cdp_listeners(self._page)
        await self._page.get(url)
        return self._page

    async def create_tab(self, url: str | None = None) -> tuple[str, zd.Tab]:
        """Create a new tab and return its ID."""
        tab = await self._open_background_tab()

        # Set up CDP listeners before loading ``url`` so its requests are logged
        await self._setup_cdp_listeners(tab)
        if url:
            await tab.get(url)

        self._tab_counter += 1
        tab_id = f"tab_{self._tab_counter}"
        self._tabs[tab_id] = tab
        return tab_id, tab

    async def switch_tab(self, tab_id: str) -> zd.Tab:
        """Make a tab the current one, without raising the browser window."""
        if tab_id not in self._tabs:
            raise ValueError(f"Tab not found: {tab_id}")
        self._page = self._tabs[tab_id]
        return self._page

    async def close_tab(self, tab_id: str) -> None:
        """Close a specific tab."""
        if tab_id not in self._tabs:
            raise ValueError(f"Tab not found: {tab_id}")
        tab = self._tabs[tab_id]
        await tab.close()
        del self._tabs[tab_id]

        # If closed tab was current, switch to another
        if self._page == tab:
            if self._tabs:
                self._page = list(self._tabs.values())[0]
            else:
                self._page = None

    def get_all_tabs(self) -> dict[str, str]:
        """Get all open tabs with their URLs."""
        result = {}
        for tab_id, tab in self._tabs.items():
            url = getattr(tab, "url", "unknown")
            result[tab_id] = url
        return result

    def get_network_logs(self, limit: int = 100) -> list[dict[str, Any]]:
        """Get recent network logs."""
        return self._network_logs[-limit:]

    def get_console_logs(self, limit: int = 100) -> list[dict[str, Any]]:
        """Get recent console logs."""
        return self._console_logs[-limit:]

    def clear_logs(self) -> None:
        """Clear all logs."""
        self._network_logs = []
        self._console_logs = []
        self._pending_requests = {}

    def start_recording(self) -> None:
        """Start capturing action tool calls, dropping any earlier capture."""
        self._recording = True
        self._recorded_actions = []

    def stop_recording(self) -> list[dict[str, Any]]:
        """Stop capturing and return the recorded actions."""
        self._recording = False
        return list(self._recorded_actions)

    def record_action(self, action: str, params: dict[str, Any]) -> None:
        """Append one tool call to the recording, if one is active."""
        if self._recording:
            self._recorded_actions.append({"action": action, "params": dict(params)})
