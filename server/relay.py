"""
Relay: the single persistent middleman.

Owns both ports so multiple MCP server instances (Claude Code, Claude Desktop)
can share ONE extension connection.

  Extension      --ws 7865-->  RELAY  <--ws 7866--  MCP server instances
  (one)                                              (many)

Routing is pure plumbing: every message carries an "id" (the UUID-matched
request/response pattern). Command comes in on 7866 -> relay remembers which
client sent that id -> forwards to extension. Response comes back on 7865 with
the same id -> relay looks up the client -> sends it back. The relay never
invents ids, it just reads them.

Run this ONCE, leave it running:
    .venv\\Scripts\\python.exe relay.py
"""
import asyncio
import hmac
import json
import os
import secrets
import sys
import time
from http import HTTPStatus
import websockets

# Default websockets max frame is 1 MB. A base64 screenshot can exceed that and
# the frame gets rejected mid-flight, which looks like a hang. Raise it.
MAX_SIZE = 16 * 1024 * 1024

# --- Security (2026-12-20) -------------------------------------------------
# Both ports listen on loopback only, but any local program and any web page
# open in a browser could connect (browsers do not block WebSockets to
# localhost the way they block fetch). So:
#  7866 (MCP clients): must send "Authorization: Bearer <token>"; the token is a
#        random secret in a file under the user's profile. Any connection with
#        an Origin header (= opened by a web page) is refused outright.
#  7865 (extension): Origin must be a browser-extension origin, and only the
#        first one ever seen (saved to extension.origin). A web page posing as
#        the extension would otherwise receive Claude's commands and could feed
#        it fake page text.
HOME = os.environ.get("OPERA_MCP_HOME") or os.path.join(
    os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "opera-mcp")
TOKEN_FILE = os.path.join(HOME, "relay.token")
ORIGIN_FILE = os.path.join(HOME, "extension.origin")
EXT_PORT = int(os.environ.get("OPERA_MCP_EXT_PORT", "7865"))
CLIENT_PORT = int(os.environ.get("OPERA_MCP_CLIENT_PORT", "7866"))
WEB_SCHEMES = ("http:", "https:", "file:", "null", "data:", "blob:")


def load_token():
    os.makedirs(HOME, exist_ok=True)
    if not os.path.exists(TOKEN_FILE):
        with open(TOKEN_FILE, "w") as f:
            f.write(secrets.token_urlsafe(32))
        log(f"created a new token in {TOKEN_FILE}")
    with open(TOKEN_FILE) as f:
        return f.read().strip()


def deny(connection, status, why, port):
    log(f"REFUSED on {port}: {why}")
    return connection.respond(status, f"opera-mcp relay refused: {why}\n")


def check_client(connection, request):
    origin = request.headers.get("Origin")
    if origin is not None:
        return deny(connection, HTTPStatus.FORBIDDEN, f"browser origin {origin!r} (web pages may not command the relay)", CLIENT_PORT)
    auth = request.headers.get("Authorization", "")
    given = auth[7:] if auth.startswith("Bearer ") else ""
    if not given or not hmac.compare_digest(given, TOKEN):
        return deny(connection, HTTPStatus.UNAUTHORIZED, "missing or wrong token", CLIENT_PORT)
    return None


def check_extension(connection, request):
    origin = (request.headers.get("Origin") or "").strip()
    if not origin or origin.lower().startswith(WEB_SCHEMES) or "://" not in origin:
        return deny(connection, HTTPStatus.FORBIDDEN, f"origin {origin or 'none'!r} is not a browser extension", EXT_PORT)
    if os.path.exists(ORIGIN_FILE):
        with open(ORIGIN_FILE) as f:
            pinned = f.read().strip()
        if origin != pinned:
            return deny(connection, HTTPStatus.FORBIDDEN, f"extension {origin!r} is not the pinned one ({pinned}); "
                        f"delete {ORIGIN_FILE} to re-pin", EXT_PORT)
    else:
        with open(ORIGIN_FILE, "w") as f:
            f.write(origin)
        log(f"pinned the extension origin {origin} (first one seen) in {ORIGIN_FILE}")
    return None

extension = None      # the ONE extension WebSocket connection (or None)
clients = {}          # request_id -> the MCP client WebSocket that asked


def log(msg):
    ts = time.strftime("%H:%M:%S")
    print(f"[{ts}][relay] {msg}", file=sys.stderr, flush=True)


async def send_heartbeats(ws):
    """Send a heartbeat every 20s so the extension's MV3 service worker never
    hits its 30s idle timeout. Receiving a message resets the worker's timer.
    The extension ignores these messages."""
    try:
        while True:
            await asyncio.sleep(20)
            await ws.send(json.dumps({"type": "heartbeat"}))
    except (websockets.ConnectionClosed, asyncio.CancelledError):
        pass


# Port 7865: the extension connects here. Messages arriving are RESPONSES.
async def handle_extension(ws):
    global extension
    extension = ws
    log("extension CONNECTED")
    heartbeat = asyncio.create_task(send_heartbeats(ws))
    try:
        async for raw in ws:
            data = json.loads(raw)
            req_id = data.get("id")
            client_ws = clients.pop(req_id, None)
            if client_ws is not None:
                await client_ws.send(raw)          # forward response verbatim
                log(f"routed response id={req_id} -> client")
            else:
                log(f"response id={req_id} had no waiting client (dropped)")
    except websockets.ConnectionClosed:
        pass
    finally:
        heartbeat.cancel()
        extension = None
        log("extension DISCONNECTED")


# Port 7866: MCP server instances connect here. Messages arriving are COMMANDS.
async def handle_client(ws):
    log("mcp client CONNECTED")
    try:
        async for raw in ws:
            data = json.loads(raw)
            req_id = data.get("id")
            if extension is None:
                # No extension to serve this command - reply with an error so the
                # MCP tool fails fast instead of hanging until timeout.
                await ws.send(json.dumps({"id": req_id, "error": "no extension connected"}))
                log(f"command id={req_id} rejected (no extension)")
                continue
            clients[req_id] = ws                   # remember who to reply to
            await extension.send(raw)              # forward command verbatim
            log(f"routed command id={req_id} -> extension")
    except websockets.ConnectionClosed:
        pass
    finally:
        # This client died. Purge any pending ids that pointed at it, or the
        # dict leaks one entry per never-answered request.
        dead = [rid for rid, c in clients.items() if c is ws]
        for rid in dead:
            clients.pop(rid, None)
        log(f"mcp client DISCONNECTED (purged {len(dead)} pending)")


async def main():
    # Single-instance guard: if the ports are already bound, another relay is
    # running. Exit cleanly with a clear message instead of crashing on the
    # swallowed OSError that cost us hours last time.
    global TOKEN
    TOKEN = load_token()
    try:
        ext_server = await websockets.serve(handle_extension, "localhost", EXT_PORT, max_size=MAX_SIZE,
                                            process_request=check_extension)
        mcp_server = await websockets.serve(handle_client, "localhost", CLIENT_PORT, max_size=MAX_SIZE,
                                            process_request=check_client)
    except OSError as e:
        log(f"could not bind ports - relay already running? exiting. ({e})")
        return
    log(f"listening: extension on {EXT_PORT}, mcp clients on {CLIENT_PORT} (token + origin checks on)")
    # Block forever - keep both servers alive.
    await asyncio.Future()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log("shutting down")
