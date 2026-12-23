# Tool reference

112 tools across 23 modules. Full signatures live in the module docstrings
(`src/tools/*.py`); this page is a flat catalogue.

## Browser lifecycle (`browser.py`)

- `start_browser(headless, user_data_dir, proxy, browser_args, browser_executable_path)`
- `stop_browser()`
- `get_browser_status()`

## Navigation (`navigation.py`)

- `navigate(url, new_tab)`
- `go_back()`, `go_forward()`, `reload_page()`
- `get_page_info()`

## Tabs (`tabs.py`)

- `new_tab(url)`, `list_tabs()`, `switch_tab(tab_id)`, `close_tab(tab_id)`

## Elements (`elements.py`)

- `click(selector, text)`, `type_text(text, selector)`, `clear_input(selector)`
- `click_shadow(selector, max_depth)`, `describe_shadow(selector, max_depth)`
- `focus_element(selector)`, `select_option(selector, value)`
- `upload_file(selector, file_path)`
- `highlight_element(selector, color, duration)` - outline for visual debugging
- `hide_element(selector)`, `remove_element(selector)` - popups, cookie banners, ads

## Query (`query.py`)

- `find_element(selector)`, `find_all_elements(selector)`
- `get_element_text(selector)`, `get_element_attribute(selector, attr)`
- `find_buttons()`, `find_inputs()`

## Content (`content.py`)

- `get_content()`, `get_text_content()`
- `get_interaction_tree()` - the token-optimised DOM walker
- `get_links(filter_text, internal_only, limit)`
- `extract_table(selector, format, max_rows)` - `json` or `markdown`
- `extract_structured_data(max_chars, offset)` - JSON-LD, OpenGraph, Twitter, meta tags
- `scroll(direction, pixels)`, `scroll_to_element(selector)`

## Storage - legacy (`storage.py`)

`document.cookie` and `localStorage` only. For full-fidelity cookies use
the `cookies` module.

- `get_cookies()`, `set_cookie(name, value, domain)`
- `get_local_storage()`, `set_local_storage(key, value)`
- `clear_storage()`

## Logging (`logging.py`)

- `get_network_logs(limit)`, `get_console_logs(limit)`, `clear_logs()`
- `wait_for_network(timeout, idle_time)`, `wait_for_request(url_pattern, timeout, method)`
- `get_network_response_body(url_pattern, method, max_chars, offset)` - body of the
  latest matching captured request

## Forms (`forms.py`)

- `fill_form(fields)`, `submit_form(selector)`
- `press_key(key)`, `press_enter()`, `mouse_click(x, y)`

## Utils (`utils.py`)

- `screenshot(save_path, full_resolution)`, `screenshot_element(selector, save_path)`
- `execute_js(script)`, `wait(seconds)`
- `wait_for_element(selector, timeout)`, `wait_for_text(text, timeout)`
- `download_file(url, save_path)` - in-page fetch with the session's cookies
- `run_security_audit()`

## Stealth (`stealth.py`)

- `bypass_cloudflare(timeout, click_delay)` - solve Turnstile
- `is_cloudflare_challenge_present(timeout)` - fast probe
- `set_user_agent(ua, accept_language, platform)`, `clear_user_agent()`
- `set_locale(locale)`, `set_timezone(tz)`
- `set_geolocation(lat, lon, accuracy)`

## Human-like input (`humanlike.py`)

- `human_click(selector, text, move_duration)` - bezier path + natural click
- `human_type(text, selector, wpm)` - gaussian inter-keystroke delays
- `estimated_typing_duration(char_count, wpm)`

## Emulation (`emulation.py`)

- `set_viewport(w, h, dpr, mobile)`, `restore_viewport()`
- `set_device(profile)`, `list_devices()`
  (`iphone-15-pro`, `pixel-8`, `ipad-pro`, `desktop-1080p`)
- `set_cpu_throttle(rate)`
- `set_network_conditions(profile)`, `list_network_profiles()`
  (`offline`, `slow-3g`, `fast-3g`, `4g`, `no-throttling`)
- `emulate_media(media, prefers_color_scheme)`

## DevTools (`devtools.py`)

- `start_trace(categories)`, `stop_trace(file_path)` - DevTools-loadable JSON
- `take_heap_snapshot(file_path)` - standard `.heapsnapshot`

## Lighthouse (`lighthouse.py`)

- `run_lighthouse(url, categories, form_factor, output_path)`
- `check_lighthouse_available()`

## Screencast (`screencast.py`)

- `start_screencast(output_dir, fmt, quality, max_width, every_nth_frame)`
- `stop_screencast()`
- `export_screencast_mp4(frames_dir, output_path, fps)` - stitch frames via ffmpeg
- `check_ffmpeg_available()`

## Accessibility (`accessibility.py`)

- `get_accessibility_snapshot(max_nodes, interesting_only)`
- `click_by_uid(uid)`
- `describe_uid(uid)`

## Cookies - full fidelity (`cookies.py`)

CDP-level; sees HTTP-only cookies and all origins.

- `export_cookies(file_path)`, `import_cookies(file_path)`
- `list_all_cookies()`, `clear_all_cookies()`
- `use_default_browser_cookies(domains)` - copy the user's own cookies from
  their default browser, after asking them

`use_default_browser_cookies` asks the user through MCP elicitation and reads
nothing until they say yes. The prompt names the browser and the sites, or
says "ALL sites" when `domains` is left out. A client that cannot show the
prompt is refused, unless the user starts the server with
`ZENDRIVER_MCP_ALLOW_BROWSER_COOKIES=1`.

Ticking "always allow" in the prompt skips it from then on for those sites and
their subdomains, in that browser. It is not offered for "ALL sites". The
choice is kept in `~/.zendriver-mcp/cookie-consent.json`; remove a site from
that file, or delete the file, to be asked again.

Supported on macOS and Linux: Firefox, Zen, LibreWolf, Chrome, Arc, Brave,
Edge, Vivaldi, Opera, Chromium and Safari. Chromium browsers on macOS make
the Keychain show its own prompt once. Safari needs Full Disk Access for the
app that runs the server. Firefox-family browsers keep session cookies (no
expiry date) in their session-restore file, which they rewrite every 15
seconds or so; a login from a moment ago may need a second try.

## Network control (`network_control.py`)

- `block_urls(patterns)`, `unblock_all_urls()`
- `set_extra_headers(headers)`
- `bypass_service_worker(bypass)`

## Permissions (`permissions.py`)

- `grant_permissions(permissions, origin)`
- `reset_permissions()`
- `list_permission_names()`

## Proxy (`proxy.py`)

Browser proxy is set at launch via `--proxy-server`, so these tools restart
the browser. Session state in a `user_data_dir` survives the restart.

- `configure_proxy(proxy_url, user_data_dir, headless)`
- `clear_proxy(user_data_dir, headless)`

## Interception (`interception.py`)

`Fetch.enable`-powered mocking and blocking. More flexible than
`block_urls` - arbitrary status + body + headers.

- `mock_response(url_pattern, status, body, headers)` - returns `rule_id`
- `fail_requests(url_pattern, error_reason)` - returns `rule_id`
- `list_interceptions()`
- `stop_interception(rule_id)` - omit for clear-all

## Recording (`recording.py`)

Captures action tools (navigation, clicks, typing, scrolling, waits) at
the tool boundary. A replay validates every step first and stops at the
first failing one.

- `start_recording()`, `stop_recording()` - returns the actions as JSON
- `replay_action_sequence(sequence)`
