import json
import os
from dotenv import load_dotenv
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlparse
load_dotenv()

HOST = "localhost"
PORT = 3000


class TokenCapture:
    def __init__(self) -> None:
        self.token_data = None
        self.event = threading.Event()


CAPTURE = TokenCapture()


def build_authorize_url(client_id: str, redirect_uri: str, scopes: list[str]) -> str:
    query = urlencode(
        {
            "response_type": "token",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": " ".join(scopes),
            "force_verify": "true",
        }
    )
    return f"https://id.twitch.tv/oauth2/authorize?{query}"


class CallbackHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        parsed = urlparse(self.path)

        if parsed.path == "/":
            page = """<!doctype html>
<html>
<head><meta charset="utf-8"><title>Twitch Token Capture</title></head>
<body>
<p>Waiting for Twitch OAuth response...</p>
<script>
const hash = window.location.hash.startsWith('#') ? window.location.hash.slice(1) : '';
if (hash) {
  fetch('/token', {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: hash
  }).then(() => {
    document.body.innerHTML = '<p>Token captured. You can close this tab.</p>';
  }).catch(() => {
    document.body.innerHTML = '<p>Could not capture the token. Check the terminal output.</p>';
  });
}
</script>
</body>
</html>"""
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(page.encode("utf-8"))
            return

        self.send_response(404)
        self.end_headers()

    def do_POST(self) -> None:
        if self.path != "/token":
            self.send_response(404)
            self.end_headers()
            return

        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length).decode("utf-8")
        data = {key: values[0] for key, values in parse_qs(body).items()}
        CAPTURE.token_data = data
        CAPTURE.event.set()

        self.send_response(204)
        self.end_headers()

    def log_message(self, format: str, *args) -> None:
        return


def main() -> int:
    client_id = os.getenv("TWITCH_CLIENT_ID", "").strip()
    if not client_id:
        print("Set TWITCH_CLIENT_ID first.")
        return 1

    redirect_uri = f"http://{HOST}:{PORT}"
    scopes = ["chat:read", "chat:edit"]
    authorize_url = build_authorize_url(client_id, redirect_uri, scopes)

    server = HTTPServer((HOST, PORT), CallbackHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    print("Open this URL and authorize with the Twitch account you want the bot to use:")
    print(authorize_url)
    print()
    print("If your browser does not open automatically, copy the URL above manually.")
    webbrowser.open(authorize_url)

    CAPTURE.event.wait()
    server.shutdown()

    token = CAPTURE.token_data.get("access_token", "")
    scope = CAPTURE.token_data.get("scope", "")
    token_type = CAPTURE.token_data.get("token_type", "")

    print()
    print("Captured token data:")
    print(json.dumps(CAPTURE.token_data, indent=2))
    print()
    print("Put this in your .env file:")
    print(f"TWITCH_BOT_OAUTH_TOKEN=oauth:{token}")
    print(f"TWITCH_BOT_USERNAME=<the Twitch login name for the account you authorized>")
    print(f"# scopes: {scope}")
    print(f"# token_type: {token_type}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
