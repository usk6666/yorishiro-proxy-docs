#!/usr/bin/env python3
"""Build the redirect pages that replace the retired documentation site.

Usage:
  build.py --out DIR              write one redirect page per row of redirects.tsv
  build.py --check REPO --out DIR first verify every destination against a
                                  checkout of usk6666/yorishiro-proxy, and write
                                  nothing if one is missing
  build.py --verify SITE          after publishing, open every old page on SITE
                                  and the destination it names

Standard library only.
"""
import argparse
import html
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_URL = "https://github.com/usk6666/yorishiro-proxy"
DOCS_URL = REPO_URL + "/blob/main/docs/README.md"

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Moved - yorishiro-proxy documentation</title>
<link rel="canonical" href="{url}">
{script}<meta http-equiv="refresh" content="0; url={url}">
<style>body{{font:16px/1.6 system-ui,sans-serif;max-width:40rem;margin:4rem auto;padding:0 1rem}}</style>
</head>
<body>
<h1>This page has moved</h1>
<p>Continue to <a href="{url}">{label}</a>.</p>
{note}<p>The yorishiro-proxy documentation now lives in the <a href="{docs}">main repository</a>.</p>
</body>
</html>
"""

# Keeps the #section of an old link. GitHub shows the top of the page when the
# section does not exist there. Without JavaScript the meta refresh still works.
SCRIPT = "<script>location.replace({url} + location.hash)</script>\n"

NOT_FOUND = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Page not found - yorishiro-proxy documentation</title>
<style>body{{font:16px/1.6 system-ui,sans-serif;max-width:40rem;margin:4rem auto;padding:0 1rem}}</style>
</head>
<body>
<h1>Page not found</h1>
<p>This documentation site is retired. The documentation now lives in the main repository:
<a href="{docs}">table of contents</a>.</p>
</body>
</html>
"""


def load():
    rows = []
    for n, line in enumerate((HERE / "redirects.tsv").read_text("utf-8").splitlines(), 1):
        if not line or line.startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) not in (3, 4) or cols[2] not in ("moved", "covered", "nearest"):
            sys.exit(f"redirects.tsv:{n}: malformed row")
        rows.append((cols[0], cols[1], cols[2], cols[3] if len(cols) == 4 else ""))
    pages = [r[0] for r in rows]
    if len(set(pages)) != len(pages):
        sys.exit("redirects.tsv: duplicate page")
    return rows


def target_url(target):
    # A leading slash is a page of the repository itself, not a file in it.
    return REPO_URL + target if target.startswith("/") else f"{REPO_URL}/blob/main/{target}"


def out_path(page):
    return "index.html" if page == "index" else f"{page}/index.html"


def slugs(markdown):
    """Heading anchors as GitHub makes them."""
    seen, found, fence = {}, set(), None
    for line in markdown.splitlines():
        m = re.match(r"\s*(`{3,}|~{3,})", line)
        if m:
            if fence is None:
                fence = m.group(1)
            elif m.group(1).startswith(fence):
                fence = None
            continue
        m = None if fence else re.match(r"#{1,6}\s+(.*?)\s*#*$", line)
        if not m:
            continue
        text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", m.group(1))
        slug = re.sub(r"[^\w\- ]", "", text.lower()).replace(" ", "-")
        n = seen.get(slug, 0)
        seen[slug] = n + 1
        found.add(f"{slug}-{n}" if n else slug)
    return found


def check(rows, repo):
    bad = []
    for page, target, _, _ in rows:
        if target.startswith("/"):
            continue
        path, _, anchor = target.partition("#")
        f = Path(repo) / path
        if not f.is_file():
            bad.append(f"{page}: {path} does not exist")
        elif anchor and anchor not in slugs(f.read_text("utf-8")):
            bad.append(f"{page}: {path} has no section #{anchor}")
    return bad


def fetch(url):
    """Return (status, body), retrying a few times on errors and throttling."""
    for wait in (2, 5, 15, 0):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "yorishiro-proxy-docs-verify"})
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            status = e.code
            if status == 404:
                break
        except OSError as e:
            status = str(e)
        time.sleep(wait)
    return status, ""


def verify(rows, site):
    bad, opened = [], {}
    for page, target, _, _ in rows:
        want = target_url(target)
        old = site.rstrip("/") + "/" + ("" if page == "index" else page + "/")
        status, body = fetch(old)
        m = re.search(r'http-equiv="refresh" content="0; url=([^"]+)"', body)
        if status != 200 or not m or html.unescape(m.group(1)) != want:
            bad.append(f"{old}: not the expected redirect (status {status})")
            continue
        dest = want.partition("#")[0]
        if dest not in opened:
            opened[dest] = fetch(dest)[0]
        if opened[dest] != 200:
            bad.append(f"{old}: {dest} answered {opened[dest]}")
    return bad


def build(rows, out):
    for page, target, _, note in rows:
        url = target_url(target)
        dest = out / out_path(page)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(PAGE.format(
            url=html.escape(url),
            label=html.escape("the releases page" if target == "/releases" else target.partition("#")[0]),
            script="" if "#" in target else SCRIPT.format(url=json.dumps(url)),
            note=f"<p>{html.escape(note)}</p>\n" if note else "",
            docs=DOCS_URL,
        ), "utf-8")
    (out / "404.html").write_text(NOT_FOUND.format(docs=DOCS_URL), "utf-8")
    (out / ".nojekyll").touch()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path)
    ap.add_argument("--check", metavar="REPO", type=Path)
    ap.add_argument("--verify", metavar="SITE")
    args = ap.parse_args()
    rows = load()
    if args.check:
        bad = check(rows, args.check)
        for b in bad:
            print(b, file=sys.stderr)
        if bad:
            sys.exit(f"{len(bad)} of {len(rows)} destinations are missing; nothing was written")
        print(f"all {len(rows)} destinations exist")
    if args.out:
        build(rows, args.out)
        print(f"wrote {len(rows)} redirect pages to {args.out}")
    if args.verify:
        bad = verify(rows, args.verify)
        for b in bad:
            print(b, file=sys.stderr)
        if bad:
            sys.exit(f"{len(bad)} of {len(rows)} old pages do not reach their destination")
        print(f"all {len(rows)} old pages reach their destination")


if __name__ == "__main__":
    main()
