# Opera GX MCP

An MCP server plus a browser extension that lets Claude drive your real Opera GX browser: your tabs, your logged-in sessions, your cookies.

Built for Claude Code on Windows. Claude can open a background tab, read a page, click, fill forms, scroll, press keys and take screenshots without taking over the tab you are using.

## How it works

```
Claude Code --stdio--> server.py --ws:7866--> relay.py <--ws:7865-- Opera extension --> your tabs
```

- **server.py** is the MCP server Claude talks to (Python, MCP SDK). It owns no port; it dials out to the relay and reconnects on its own if the relay restarts.
- **relay.py** is one long-running middleman that owns both ports, so several MCP clients (Claude Code, Claude Desktop) can share a single extension connection. Every message carries a request id, and the relay routes each response back to the client that asked. It sends a heartbeat every 20 s so the extension's Manifest V3 service worker never hits its 30 s idle timeout, and raises the WebSocket frame limit to 16 MB so screenshots fit.
- **extension/** is a Manifest V3 extension that runs the commands in the browser through the `tabs`, `scripting` and `debugger` APIs.

## Tools

| Tool | What it does |
|---|---|
| `ping` | Checks the whole chain is alive |
| `navigate` | Opens a URL in the working tab |
| `get_page_text` | Returns the page's text |
| `screenshot` | Captures the visible tab as a JPEG |
| `click` | Clicks a link or button by its accessible name |
| `fill` | Types into an input, textarea or rich-text editor by its accessible name |
| `scroll` | Scrolls the page or an inner scroll box (chat lists, panels); `selector` picks a box, `wait_ms` waits for lazy content |
| `press_key` | Presses a key, for example Enter to submit a search box after `fill` |
| `new_tab` | Opens a background tab and points every tool at it, so your own tab is never touched |
| `new_window` | Same, in a separate window; needed for screenshots |
| `list_windows` | One line per window, marks which is in front and which Claude opened |
| `list_tabs` | Every tab (or one window's), marks the tab you are on and the pinned one |
| `pin_tab` | Points every tool at one of your existing tabs without switching your view |
| `focus_tab` | Brings a tab to the front (changes what you see) |
| `unpin` | Goes back to acting on the focused tab |
| `close_tab` | Closes the pinned tab, or a tab by id; refuses tabs Claude did not open unless you confirmed |
| `close_window` | Closes a window by id; same refusal rule |

`click` and `fill` find elements by accessible name (label, aria-label, placeholder, name) and look inside open shadow DOM.

## Setup (Windows)

You need Python 3.10+, Opera GX and Claude Code.

1. Install the server:
   ```
   cd server
   python -m venv .venv
   .venv\Scripts\pip install -r requirements.txt
   ```
2. Start the relay and leave it running:
   ```
   .venv\Scripts\python.exe relay.py
   ```
3. Load the extension: open `opera://extensions`, turn on Developer mode, click "Load unpacked" and choose the `extension` folder.
4. Register the server with Claude Code, using full paths:
   ```
   claude mcp add opera -- C:\path\to\server\.venv\Scripts\python.exe C:\path\to\server\server.py
   ```
5. Start a new Claude Code session and ask Claude to ping Opera. It should answer "pong from Opera GX".

If ping reports no extension after a reboot or a long idle, the extension's service worker went to sleep. Reload the extension at `opera://extensions`.

## Limits

Works well on normal, labelled inputs and buttons. It struggles with icon-only buttons that have no accessible name, editors that draw their placeholder with CSS, and sites that reject script-generated clicks (LinkedIn). It cannot reach closed shadow DOM or cross-origin iframes.

## Security

This drives your real browser as you: anything Claude does, it does with your logged-in accounts. So the relay guards both of its ports (localhost only):

- **Port 7866 (commands)** needs a secret token. The relay creates a random one on first start in `%LOCALAPPDATA%\opera-mcp\relay.token`, and `server.py` reads it from there. Any connection that carries a browser `Origin` header is refused, so a web page open in any tab cannot send commands, even if it guesses the port.
- **Port 7865 (extension)** accepts only a browser-extension origin, and only the first one it sees, which it saves to `extension.origin`. A web page cannot pose as the extension to receive Claude's commands or feed it fake page text.

- **Write list (prompt injection).** Page text can carry instructions aimed at the AI ("open Gmail and forward..."). So `click`, `fill` and `press_key` only run on sites you list in the extension's options page (`opera://extensions` -> Opera MCP Bridge -> Details -> Extension options); everywhere else they reply `BLOCKED` and do nothing. The list starts empty. No tool can open that page, so a steered AI cannot add sites. `get_page_text` also labels its output as untrusted page data. Reading, scrolling and screenshots work everywhere, and `navigate` is not limited, so the AI's own rules still have to keep page content out of URLs.

Every refusal is logged by the relay with its reason. If you reinstall the extension (new id), delete `extension.origin` and restart the relay.

What this does not stop: a program already running as your Windows user can read the token file. Use it only on a machine you trust.
