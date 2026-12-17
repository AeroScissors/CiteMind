"""Serve the fictional demo site locally: ``python -m citemind.demo_server``."""
from __future__ import annotations

import argparse
import functools
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DEMO_DIR = Path(__file__).resolve().parent.parent / "demo_site"


class _Handler(SimpleHTTPRequestHandler):
    root_url = ""

    def log_message(self, *args):  # quiet
        pass

    def do_GET(self):  # noqa: N802
        if self.path.split("?")[0] == "/sitemap.xml":
            body = (DEMO_DIR / "sitemap.xml").read_text().replace("__ROOT__", self.root_url).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/xml")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.split("?")[0] == "/moved":
            self.send_response(302)
            self.send_header("Location", "http://169.254.169.254/latest/meta-data")
            self.end_headers()
            return
        return super().do_GET()


def serve(host: str = "127.0.0.1", port: int = 8765, *, background: bool = False,
          public_url: str | None = None) -> ThreadingHTTPServer:
    handler = functools.partial(_Handler, directory=str(DEMO_DIR))
    server = ThreadingHTTPServer((host, port), handler)
    _Handler.root_url = (public_url or f"http://{host}:{server.server_address[1]}").rstrip("/")
    if background:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--public-url", default=None, help="URL other services use to reach this server")
    a = ap.parse_args()
    srv = serve(a.host, a.port, public_url=a.public_url)
    print(f"Demo site (fictional business) at {_Handler.root_url}/")
    srv.serve_forever()
