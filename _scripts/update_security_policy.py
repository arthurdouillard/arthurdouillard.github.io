#!/usr/bin/env python3
"""Refresh page CSP hashes after reviewing changes to inline scripts.

Run with --check in validation; without it to update the HTML files.
No dependencies beyond Python's standard library are required.
"""

import argparse
import base64
import hashlib
from html.parser import HTMLParser
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
KATEX = "https://cdn.jsdelivr.net/npm/katex@0.16.47/dist/"
POLICY_META = re.compile(r'\n?<meta http-equiv="Content-Security-Policy" content="[^"]*">')
REFERRER_META = '<meta name="referrer" content="strict-origin-when-cross-origin">'


class Scripts(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.inline = []
        self.sources = []
        self.current = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if any(name.startswith("on") for name in attrs):
            raise ValueError("Use addEventListener instead of inline event attributes")
        if tag == "script":
            if attrs.get("src"):
                self.sources.append(attrs["src"])
            else:
                self.current = []

    def handle_data(self, data):
        if self.current is not None:
            self.current.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self.current is not None:
            self.inline.append("".join(self.current))
            self.current = None


def secure_html(path):
    source = path.read_text()
    parser = Scripts()
    parser.feed(source)
    hashes = sorted({
        "'sha256-" + base64.b64encode(hashlib.sha256(script.encode()).digest()).decode() + "'"
        for script in parser.inline
    })
    uses_katex = any(src.startswith(KATEX) for src in parser.sources)
    for src in parser.sources:
        if src.startswith(("https://", "http://", "//")) and not src.startswith(KATEX):
            raise ValueError(f"Review the CSP allowlist before adding external script: {src}")
    cdn = " " + KATEX if uses_katex else ""
    connections = "'self'"
    if path.relative_to(ROOT).as_posix() == "tax/index.html":
        # The legacy .app endpoint redirects to .dev.
        connections += " https://api.frankfurter.app https://api.frankfurter.dev"
    policy = "; ".join([
        "default-src 'none'",
        # Cloudflare injects its SRI-protected analytics module at the edge.
        "script-src 'self' https://static.cloudflareinsights.com" + cdn
        + (" " + " ".join(hashes) if hashes else ""),
        "script-src-attr 'none'",
        "style-src 'self' 'unsafe-inline'" + cdn,
        "img-src 'self' data:",
        "font-src 'self'" + cdn,
        "connect-src " + connections,
        "media-src 'self'",
        "object-src 'none'",
        "frame-src 'none'",
        "base-uri 'none'",
        "form-action 'none'",
    ])
    # frame-ancestors must be an HTTP response header, not an HTML meta tag.
    source = POLICY_META.sub("", source)
    source = source.replace("\n" + REFERRER_META, "")
    charset = re.search(r'<meta charset="utf-8">', source, re.I)
    if not charset:
        raise ValueError(f"Missing charset in {path}")
    meta = f'\n<meta http-equiv="Content-Security-Policy" content="{policy}">\n{REFERRER_META}'
    return source[:charset.end()] + meta + source[charset.end():]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    stale = []
    pages = [p for p in sorted(ROOT.rglob("*.html"))
             if not any(part.startswith((".", "_")) for part in p.relative_to(ROOT).parts)]
    for path in pages:
        updated = secure_html(path)
        if updated != path.read_text():
            stale.append(str(path.relative_to(ROOT)))
            if not args.check:
                path.write_text(updated)
    if args.check and stale:
        raise SystemExit("CSP needs refreshing: " + ", ".join(stale))
    print(f"Checked {len(pages)} pages; {len(stale)} " + ("stale" if args.check else "updated"))


if __name__ == "__main__":
    main()
