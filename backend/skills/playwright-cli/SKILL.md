---
name: playwright-cli
description: Automate browser interactions, test web pages and work with Playwright
  tests.
mcps:
- Playwright browser
---

# Browser Automation with playwright-cli

## Dream runtime

Use this skill for browser interactions through the `Bash` tool. Playwright CLI,
Playwright MCP, Chromium and the Playwright test runner are preinstalled in Docker.
Examples use placeholder
sites: replace them with the task's authorized target and follow its constraints.

Dream gives each intent its own CLI workspace, session registry, cache and artifacts.
Named sessions (`-s=auth`, `-s=public`) are further isolated inside that intent.
Use one interface for each flow: MCP browser and CLI have separate state and refs.
Obtain a fresh snapshot after navigation or Resume; previous element refs can expire.

On a clean Pause/finish, Dream saves cookies/localStorage/IndexedDB state and closes
that intent's browsers. Reopen the page after Resume to restore saved authentication.
Live pages, pending requests and sessionStorage are not durable checkpoints; save
application-specific transient data explicitly when needed. A hard kill may lose
changes since the last saved browser state.

Commands require the task-scoped proxy (`DREAM_PROXY=1`); otherwise use the HTTP tools
and report the browser limitation. Artifacts stay under the intent working directory.
`kill-all` is scoped to this intent and performs graceful `close-all` in Dream.
Only headless Chromium is bundled; other browsers, desktop attachment, annotation
windows and interactive test debugging require a separately configured environment.

## MCP browser tools (mcp__browser__*)

The 25 tools below are the live-browser interface (Playwright MCP). Call any of
them with ONE argument named `payload`: a JSON string of that tool's named
arguments, e.g. `{"url": "https://example.com"}`. Only the arguments listed as
required must be present. The page you control is identified by `target` (a ref
like `e12` from the accessibility snapshot) or `element` (the ref of the specific
node); exactly one of the two is expected by the action tools.

Element refs come from **browser_snapshot** — take a fresh snapshot after every
navigation or DOM change; refs expire when the page re-renders. Prefer snapshots
over screenshots: they are text, cheap, and contain the refs you click on. Use
**browser_take_screenshot** only to show the user something or when the snapshot
misses visual layout.

| Tool | Arguments (required marked *) | Purpose |
|---|---|---|
| browser_navigate | url* | Open a URL. Scope-checked against the task target. |
| browser_snapshot | target, filename, depth, boxes | Accessibility tree of the page — your main view. |
| browser_take_screenshot | element, target, type, filename, fullPage, scale* | PNG of the page (scale* is the filename scale). |
| browser_click | element, target*, doubleClick, button, modifiers | Click an element ref. |
| browser_type | element, target*, text*, submit, slowly | Type into an editable element. |
| browser_fill_form | fields* | Fill several fields at once; fields* = array of `{target, value}` (or ref pairs). |
| browser_select_option | element, target*, values* | Pick dropdown option(s) by value. |
| browser_hover | element, target* | Hover over an element. |
| browser_drag | startElement, startTarget*, endElement, endTarget* | Drag and drop between two refs. |
| browser_drop | element, target*, paths, data | Drop files (`paths`) or MIME-typed data onto an element; at least one required. |
| browser_press_key | key* | Press a key, e.g. `"Enter"`, `"Tab"`, `"Control+A"`. |
| browser_find | text, regex, maxResults, filename | Search the snapshot for text/regexp; returns matching nodes with context — cheaper than a full snapshot when hunting one element. |
| browser_evaluate | element, target, function*, filename | Run a JS expression on the page (no `return` needed for the last expression). |
| browser_handle_dialog | accept*, promptText | Accept/dismiss a JS dialog; promptText answers prompts. |
| browser_wait_for | time, text, textGone | Wait for text to appear/disappear or `time` ms. Use after actions before snapshotting. |
| browser_tabs | action*, index, url, isolatedContext | `list`, `create`, `close`, `select` tabs. |
| browser_navigate_back | — | Go back in history. |
| browser_resize | width*, height* | Resize the window. |
| browser_emulate_media | colorScheme, reducedMotion, forcedColors, contrast, media | Emulate light/dark scheme etc. for media queries. |
| browser_console_messages | level*, all, filename | Read console output (`error`, `warning`, `log`...) — great for JS error triage. |
| browser_network_requests | static*, filter, all, filename | Numbered list of requests since page load (exclude static with static=true). |
| browser_network_request | index*, part, filename | Full headers/body of one request (use the number from the list). |
| browser_file_upload | paths | Upload one or more files to an `<input type=file>`. |
| browser_run_code_unsafe | code, filename | Arbitrary Playwright code in the server process (RCE-equivalent). Prefer browser_evaluate. |
| browser_close | — | Close the page. |

### Browser MCP workflow

1. `browser_navigate` to the URL (or `browser_tabs` action=list to find the page
   after Resume), then `browser_snapshot`.
2. Decide from the snapshot: `browser_find` to locate an element cheaply, then
   act (click/type/fill_form/select_option).
3. `browser_wait_for` (text or time) after navigation-triggering actions, then a
   FRESH `browser_snapshot` — old refs do not survive re-renders.
4. For JS errors or API traffic, use `browser_console_messages` and
   `browser_network_requests` + `browser_network_request` instead of guessing.

Notes: MCP browser state is separate from the CLI state and from HTTP tools — a
login made through MCP is not visible to the CLI and vice versa. On a clean
Pause/finish Dream saves the MCP browser state and reuses it after Resume; reopen
the page and snapshot again before acting. Navigation is scope-checked against
the task target; requests outside the target fail with a scope error.

Read the documents linked below with
`skill(name="playwright-cli", reference="references/<file>.md")`.

## Quick start

```bash
# open new browser
playwright-cli open
# navigate to a page
playwright-cli goto https://playwright.dev
# interact with the page using refs from the snapshot
playwright-cli click e15
playwright-cli type "page.click"
playwright-cli press Enter
# take a screenshot (rarely used, as snapshot is more common)
playwright-cli screenshot
# close the browser
playwright-cli close
```

## Commands

### Core

```bash
playwright-cli open
# open and navigate right away
playwright-cli open https://example.com/
playwright-cli goto https://playwright.dev
playwright-cli type "search query"
playwright-cli click e3
playwright-cli dblclick e7
# --submit presses Enter after filling the element
playwright-cli fill e5 "user@example.com"  --submit
playwright-cli drag e2 e8
# drop files or data onto an element (from outside the page)
playwright-cli drop e4 --path=./image.png
playwright-cli drop e4 --data="text/plain=hello world"
playwright-cli hover e4
playwright-cli select e9 "option-value"
playwright-cli upload ./document.pdf
playwright-cli check e12
playwright-cli uncheck e12
playwright-cli snapshot
# search the snapshot for text or a regexp, returns matching nodes with surrounding context
playwright-cli find "Sign in"
playwright-cli find --regex "Sign (in|up)"
# wrap the regexp in slashes to add flags, e.g. /i for case-insensitive
playwright-cli find --regex "/sign (in|up)/i"
playwright-cli eval "document.title"
playwright-cli eval "el => el.textContent" e5
# get element id, class, or any attribute not visible in the snapshot
playwright-cli eval "el => el.id" e5
playwright-cli eval "el => el.getAttribute('data-testid')" e5
playwright-cli dialog-accept
playwright-cli dialog-accept "confirmation text"
playwright-cli dialog-dismiss
playwright-cli resize 1920 1080
playwright-cli close
```

### Navigation

```bash
playwright-cli go-back
playwright-cli go-forward
playwright-cli reload
```

### Keyboard

```bash
playwright-cli press Enter
playwright-cli press ArrowDown
playwright-cli keydown Shift
playwright-cli keyup Shift
```

### Mouse

```bash
playwright-cli mousemove 150 300
playwright-cli mousedown
playwright-cli mousedown right
playwright-cli mouseup
playwright-cli mouseup right
playwright-cli mousewheel 0 100
```

### Save as

```bash
playwright-cli screenshot
playwright-cli screenshot e5
playwright-cli screenshot --filename=page.png
playwright-cli screenshot --hires
playwright-cli pdf --filename=page.pdf
```

### Tabs

```bash
playwright-cli tab-list
playwright-cli tab-new
playwright-cli tab-new https://example.com/page
playwright-cli tab-close
playwright-cli tab-close 2
playwright-cli tab-select 0
```

### Storage

```bash
playwright-cli state-save
playwright-cli state-save auth.json
playwright-cli state-load auth.json

# Cookies
playwright-cli cookie-list
playwright-cli cookie-list --domain=example.com
playwright-cli cookie-get session_id
playwright-cli cookie-set session_id abc123
playwright-cli cookie-set session_id abc123 --domain=example.com --httpOnly --secure
playwright-cli cookie-delete session_id
playwright-cli cookie-clear

# LocalStorage
playwright-cli localstorage-list
playwright-cli localstorage-get theme
playwright-cli localstorage-set theme dark
playwright-cli localstorage-delete theme
playwright-cli localstorage-clear

# SessionStorage
playwright-cli sessionstorage-list
playwright-cli sessionstorage-get step
playwright-cli sessionstorage-set step 3
playwright-cli sessionstorage-delete step
playwright-cli sessionstorage-clear
```

### Network

```bash
playwright-cli route "**/*.jpg" --status=404
playwright-cli route "https://api.example.com/**" --body='{"mock": true}'
playwright-cli route-list
playwright-cli unroute "**/*.jpg"
playwright-cli unroute
```

### DevTools

```bash
playwright-cli console
playwright-cli console warning
playwright-cli requests
playwright-cli request 5
playwright-cli run-code "async page => await page.context().grantPermissions(['geolocation'])"
playwright-cli run-code --filename=script.js
playwright-cli tracing-start
playwright-cli tracing-stop
playwright-cli video-start video.webm
playwright-cli video-chapter "Chapter Title" --description="Details" --duration=2000
playwright-cli video-stop

# annotate each subsequent action (click, type, ...) with a callout naming the action and highlighting the target
playwright-cli video-show-actions --duration=600 --position=top-right
playwright-cli video-hide-actions

# launch the dashboard for UI review / design feedback — user annotates the page, you receive the annotated screenshot, snapshot, and notes
playwright-cli show --annotate

# generate a Playwright locator for an element from its ref or selector
playwright-cli generate-locator e5 --raw

# show a persistent highlight overlay for an element, optionally with a custom style
playwright-cli highlight e5
playwright-cli highlight e5 --style="outline: 3px dashed red"
# hide a single element highlight, or all page highlights when no target is given
playwright-cli highlight e5 --hide
playwright-cli highlight --hide
```

## Raw output

The global `--raw` option strips page status, generated code, and snapshot sections from the output, returning only the result value. Use it to pipe command output into other tools. Commands that don't produce output return nothing.

```bash
playwright-cli --raw eval "JSON.stringify(performance.timing)" | jq '.loadEventEnd - .navigationStart'
playwright-cli --raw eval "JSON.stringify([...document.querySelectorAll('a')].map(a => a.href))" > links.json
playwright-cli --raw snapshot > before.yml
playwright-cli click e5
playwright-cli --raw snapshot > after.yml
diff before.yml after.yml
TOKEN=$(playwright-cli --raw cookie-get session_id)
playwright-cli --raw localstorage-get theme
```

For structured output wrapping every reply as JSON, pass --json
```bash
playwright-cli list --json
```

## Open parameters
```bash
# Use specific browser when creating session
playwright-cli open --browser=chrome
playwright-cli open --browser=firefox
playwright-cli open --browser=webkit
playwright-cli open --browser=msedge

# Emulate a generic mobile device (Pixel 10 for Chromium, iPhone 17 for WebKit).
# Prefer this when a mobile layout is acceptable: mobile pages are usually
# lighter, so snapshots are smaller and cheaper.
playwright-cli open --mobile
playwright-cli open --device="iPhone 15"

# Use persistent profile (by default profile is in-memory)
playwright-cli open --persistent
# Use persistent profile with custom directory
playwright-cli open --profile=./profiles/custom

# Connect to browser via Playwright Extension
playwright-cli attach --extension=chrome

# Connect to a running Chrome or Edge by channel name
playwright-cli attach --cdp=chrome
playwright-cli attach --cdp=msedge

# Connect to a running browser via CDP endpoint
playwright-cli attach --cdp=http://localhost:9222

# Start with config file
playwright-cli open --config=my-config.json

# Close the browser
playwright-cli close
# Detach from an attached browser (leaves the external browser running)
playwright-cli -s=msedge detach
# Delete user data for the default session
playwright-cli delete-data
```

## URLs with `&` on Windows

On Windows, `cmd.exe` and PowerShell treat `&` as a command separator, so URLs with multiple query parameters get truncated before `playwright-cli` runs. Escape `&` with `^&` in `cmd.exe`, or use `--%` in PowerShell:

```batch
playwright-cli goto "https://example.com/?a=1^&b=2"
```

```powershell
playwright-cli --% goto "https://example.com/?a=1&b=2"
```

## Snapshots

After each command, playwright-cli provides a snapshot of the current browser state.

```bash
> playwright-cli goto https://example.com
### Page
- Page URL: https://example.com/
- Page Title: Example Domain
### Snapshot
[Snapshot](.playwright-cli/page-2026-02-14T19-22-42-679Z.yml)
```

You can also take a snapshot on demand using `playwright-cli snapshot` command. All the options below can be combined as needed.

```bash
# default - save to a file with timestamp-based name
playwright-cli snapshot

# save to file, use when snapshot is a part of the workflow result
playwright-cli snapshot --filename=after-click.yaml

# snapshot an element instead of the whole page
playwright-cli snapshot "#main"

# limit snapshot depth for efficiency, take a partial snapshot afterwards
playwright-cli snapshot --depth=4
playwright-cli snapshot e34

# include each element's bounding box as [box=x,y,width,height]
playwright-cli snapshot --boxes

# search a large snapshot instead of capturing it all — returns matching nodes
# with 3 lines of context around each match (like grep -C)
playwright-cli find "Add to cart"
playwright-cli find --regex "\\$[0-9]+\\.[0-9]{2}"
```

## Targeting elements

By default, use refs from the snapshot to interact with page elements.

```bash
# get snapshot with refs
playwright-cli snapshot

# interact using a ref
playwright-cli click e15
```

You can also use css selectors or Playwright locators.

```bash
# css selector
playwright-cli click "#main > button.submit"

# role locator
playwright-cli click "getByRole('button', { name: 'Submit' })"

# test id
playwright-cli click "getByTestId('submit-button')"
```

## Browser Sessions

```bash
# create new browser session named "mysession" with persistent profile
playwright-cli -s=mysession open example.com --persistent
# same with manually specified profile directory (use when requested explicitly)
playwright-cli -s=mysession open example.com --profile=./profiles/custom
playwright-cli -s=mysession click e6
playwright-cli -s=mysession close  # stop a named browser
playwright-cli -s=mysession delete-data  # delete user data for persistent session

playwright-cli list
# Close all browsers
playwright-cli close-all
# Close this intent's sessions (Dream scopes this command)
playwright-cli kill-all
```

## Runtime availability

Run `playwright-cli --version` to check the bundled CLI. If it is unavailable,
report the missing runtime; the operator must rebuild the Dream Docker image.
Do not install or upgrade CLI/browser packages from a Worker.
For generated tests use `playwright test`; the test runner is already installed.

## Example: Form submission

```bash
playwright-cli open https://example.com/form
playwright-cli snapshot

playwright-cli fill e1 "user@example.com"
playwright-cli fill e2 "password123"
playwright-cli click e3
playwright-cli snapshot
playwright-cli close
```

## Example: Multi-tab workflow

```bash
playwright-cli open https://example.com
playwright-cli tab-new https://example.com/other
playwright-cli tab-list
playwright-cli tab-select 0
playwright-cli snapshot
playwright-cli close
```

## Example: Debugging with DevTools

```bash
playwright-cli open https://example.com
playwright-cli click e4
playwright-cli fill e7 "test"
playwright-cli console
playwright-cli requests
playwright-cli close
```

```bash
playwright-cli open https://example.com
playwright-cli tracing-start
playwright-cli click e4
playwright-cli fill e7 "test"
playwright-cli tracing-stop
playwright-cli close
```

## Example: Interactive session

Ask the user for UI review or design feedback. The user draws boxes on the live page and types comments; you receive the annotated screenshot, the snapshot of the marked region, and the user's notes. Use this whenever the user asks for "UI review", "design feedback", or to "ask the user what they think / want / mean":

```bash
playwright-cli open https://example.com
playwright-cli show --annotate
```

## Specific tasks

* **Running and Debugging Playwright tests** [references/playwright-tests.md](references/playwright-tests.md)
* **Request mocking** [references/request-mocking.md](references/request-mocking.md)
* **Running Playwright code** [references/running-code.md](references/running-code.md)
* **Browser session management** [references/session-management.md](references/session-management.md)
* **Storage state (cookies, localStorage)** [references/storage-state.md](references/storage-state.md)
* **Test generation (plan / generate / heal)** [references/test-generation.md](references/test-generation.md)
* **Tracing** [references/tracing.md](references/tracing.md)
* **Video recording** [references/video-recording.md](references/video-recording.md)
* **Inspecting element attributes** [references/element-attributes.md](references/element-attributes.md)
