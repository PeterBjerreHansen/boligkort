"""Tiny local server for the demo.

Usage: python3 -I scripts/serve.py [port] [directory]

- Missing tiles under /tiles/ return 204 (no content) instead of 404: empty sea/countryside tiles
  are intentionally not written, and 204 tells the map "nothing here" without console errors.
- HTML/JSON are sent with no-cache so edits show up on reload; tiles are cacheable.
"""
import functools
import http.server
import os
import sys


class Handler(http.server.SimpleHTTPRequestHandler):
    def send_head(self):
        path = self.translate_path(self.path)
        if self.path.startswith("/tiles/") and not os.path.exists(path):
            self.send_response(204)
            self.send_header("Cache-Control", "public, max-age=3600")
            self.end_headers()
            return None
        return super().send_head()

    def end_headers(self):
        if self.path.startswith("/tiles/"):
            self.send_header("Cache-Control", "public, max-age=3600")
        else:
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, fmt, *args):
        pass  # keep the console quiet


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    directory = sys.argv[2] if len(sys.argv) > 2 else "site"
    handler = functools.partial(Handler, directory=directory)
    with http.server.ThreadingHTTPServer(("127.0.0.1", port), handler) as httpd:
        print(f"Serving {directory} on http://localhost:{port}", flush=True)
        httpd.serve_forever()
