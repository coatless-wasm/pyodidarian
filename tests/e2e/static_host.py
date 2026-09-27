"""A static host for the browser tests: serves a directory under a path prefix and applies
its ``_headers`` file the way Netlify and Cloudflare Pages do, so caching is tested as a
visitor on a real host sees it (the preview server sends ``no-store`` for everything)."""

from __future__ import annotations

import re
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from pyodidarian.serve import MIME_TYPES


def parse_headers(text: str) -> list[tuple[re.Pattern[str], list[tuple[str, str]]]]:
    """The rules of a ``_headers`` file, matched as both hosts document them: a ``*`` matches
    any characters, ``/`` included, wherever it stands in a segment (Netlify: "Wildcards (*)
    can be used at any place inside of a path segment to match any character"; Cloudflare
    Pages: "a splat pattern ... will greedily match all characters. You may only include a
    single splat in the URL"). A path with two splats is refused, as Cloudflare would."""
    rules: list[tuple[re.Pattern[str], list[tuple[str, str]]]] = []
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line.startswith((" ", "\t")):
            if line.count("*") > 1:
                raise ValueError(f"{line.strip()}: Cloudflare Pages allows one splat per path")
            pattern = "^" + ".*".join(re.escape(part) for part in line.strip().split("*")) + "$"
            rules.append((re.compile(pattern), []))
        else:
            name, _, value = line.strip().partition(":")
            rules[-1][1].append((name.strip(), value.strip()))
    return rules


class StaticHost:
    def __init__(self, site: Path, prefix: str = "/") -> None:
        self.site = Path(site)
        self.prefix = prefix if prefix.endswith("/") else prefix + "/"
        self.requests: list[str] = []
        host = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                pass

            def do_HEAD(self) -> None:
                self._serve(body=False)

            def do_GET(self) -> None:
                self._serve(body=True)

            def _serve(self, *, body: bool) -> None:
                url_path = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
                host.requests.append(url_path)
                if not url_path.startswith(host.prefix):
                    self.send_error(404)
                    return
                rel = url_path[len(host.prefix) :]
                target = (host.site / rel).resolve()
                if target.is_dir():
                    target = target / "index.html"
                if not target.is_relative_to(host.site.resolve()) or not target.is_file():
                    self.send_error(404)
                    return
                data = target.read_bytes()
                self.send_response(200)
                self.send_header(
                    "Content-Type",
                    MIME_TYPES.get(target.suffix.lower(), "application/octet-stream"),
                )
                self.send_header("Content-Length", str(len(data)))
                rules_file = host.site / "_headers"
                site_path = "/" + rel
                merged: dict[str, list[str]] = {}
                if rules_file.is_file():
                    for pattern, values in parse_headers(rules_file.read_text(encoding="utf-8")):
                        if pattern.match(site_path):
                            for name, value in values:
                                merged.setdefault(name, []).append(value)
                for name, values in merged.items():
                    self.send_header(name, ", ".join(values))  # hosts join repeated headers
                self.end_headers()
                if body:
                    self.wfile.write(data)

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._httpd.daemon_threads = True
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._httpd.server_address[1]}{self.prefix}"

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
