#!/usr/bin/env python3
"""Build the portfolio into static files.

    python build.py            build into ./dist
    python build.py --serve    build, serve on http://localhost:8000 and
                               rebuild whenever a source file changes

Everything on the site comes from content/site.json. Templates, CSS and this
script only decide how that content is laid out.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import shutil
import sys
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from markupsafe import Markup, escape

from generator.diagram import DiagramError, render_diagram
from generator.og import render_icon, render_og

ROOT = Path(__file__).resolve().parent
CONTENT = ROOT / "content" / "site.json"
TEMPLATES = ROOT / "templates"
ASSETS = ROOT / "assets"
PUBLIC = ROOT / "public"
WATCHED = [ROOT / "content", TEMPLATES, ASSETS, PUBLIC]

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
PLACEHOLDER_HOSTS = {"example.com", "www.example.com"}


class ContentError(Exception):
    """A problem in content/site.json that the author can fix."""


# --------------------------------------------------------------------------
# Inline formatting: `code`, **bold** and [text](url) inside JSON strings
# --------------------------------------------------------------------------

_CODE = re.compile(r"`([^`]+)`")
_BOLD = re.compile(r"\*\*([^*]+)\*\*")
_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")


def _safe_href(url: str) -> bool:
    return url.startswith(("https://", "http://", "mailto:", "/", "#"))


def _curly(text: str) -> str:
    """Typewriter quotes to typographic ones: it's -> it’s, "x" -> “x”."""
    text = re.sub(r'(^|[\s(\[{—-])"', r"\1“", text)
    text = text.replace('"', "”")
    text = re.sub(r"(^|[\s(\[{—-])'(?=\w)", r"\1‘", text)
    return text.replace("'", "’")


def inline_md(text: object) -> Markup:
    """Escape the text, then turn `code`, **bold** and [text](url) into HTML."""
    parts = _CODE.split(str(text))  # odd positions are the contents of `code` spans
    out: list[str] = []
    for position, part in enumerate(parts):
        if position % 2:
            out.append(f"<code>{escape(part)}</code>")
            continue

        def link(match: re.Match) -> str:
            label, url = match.group(1), match.group(2)
            if not _safe_href(url.replace("&amp;", "&")):
                return match.group(0)
            rel = ' rel="noopener"' if url.startswith("http") else ""
            return f'<a href="{url}"{rel}>{label}</a>'

        html = str(escape(_curly(part)))
        html = _BOLD.sub(r"<strong>\1</strong>", html)
        out.append(_LINK.sub(link, html))
    return Markup("".join(out))


def plain(text: object) -> str:
    """The same text with the marks removed, for meta tags and preview images."""
    out = _CODE.sub(r"\1", str(text))
    out = _BOLD.sub(r"\1", out)
    return _curly(_LINK.sub(r"\1", out))


# --------------------------------------------------------------------------
# Load and check the content file
# --------------------------------------------------------------------------

def _need(obj: dict, key: str, where: str) -> object:
    if key not in obj or obj[key] in ("", None):
        raise ContentError(f'{where}: "{key}" is required')
    return obj[key]


def _check_links(links: object, where: str) -> list[dict]:
    if not isinstance(links, list):
        raise ContentError(f"{where}: links must be a list of {{label, url}} objects")
    for link in links:
        label = _need(link, "label", where)
        url = str(_need(link, "url", f"{where}, link {label!r}"))
        if not _safe_href(url):
            raise ContentError(f"{where}, link {label!r}: {url!r} must start with https://, http://, mailto: or /")
    return links


def load_content() -> tuple[dict, list[str]]:
    notes: list[str] = []
    try:
        data = json.loads(CONTENT.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ContentError(f"content/site.json is not valid JSON (line {exc.lineno}, column {exc.colno}): {exc.msg}")

    site = data.setdefault("site", {})
    profile = data.setdefault("profile", {})
    url = str(_need(site, "url", "site")).rstrip("/")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ContentError('site: "url" must be a full address such as https://yourdomain.com')
    site["url"] = url
    site["host"] = parsed.netloc
    site.setdefault("language", "en")
    site.setdefault("x_handle", "")
    _need(site, "description", "site")
    if parsed.netloc in PLACEHOLDER_HOSTS:
        notes.append('site.url is still https://example.com. Set your real domain in content/site.json '
                     "before deploying, or LinkedIn previews and the sitemap will point at the wrong place.")

    for key in ("name", "role", "statement", "email"):
        _need(profile, key, "profile")
    profile.setdefault("short_name", profile["name"])
    profile.setdefault("intro", "")
    profile.setdefault("country_code", "")
    profile["links"] = _check_links(profile.get("links", []), "profile")

    resume = str(profile.get("resume") or "")
    if resume.startswith("/"):
        if not (PUBLIC / resume.lstrip("/")).is_file():
            notes.append(f"Résumé link hidden: put your PDF at public{resume} and rebuild to show it.")
            resume = ""
    elif resume and not resume.startswith(("https://", "http://")):
        raise ContentError('profile: "resume" must be a path such as /resume.pdf or a full https:// address')
    profile["resume"] = resume

    data.setdefault("about", [])
    data.setdefault("contact", {}).setdefault("text", "")
    for group in data.setdefault("skills", []):
        _need(group, "group", "skills")
        if not isinstance(group.get("items"), list) or not group["items"]:
            raise ContentError(f"skills, {group['group']!r}: \"items\" must be a non-empty list")

    projects = data.setdefault("projects", [])
    seen: set[str] = set()
    for project in projects:
        title = str(_need(project, "title", "projects"))
        where = f"project {title!r}"
        slug = str(_need(project, "slug", where))
        if not SLUG_RE.match(slug):
            raise ContentError(f'{where}: slug {slug!r} may only use lowercase letters, digits and hyphens')
        if slug in seen:
            raise ContentError(f"{where}: the slug {slug!r} is used by more than one project")
        seen.add(slug)
        _need(project, "summary", where)

        project.setdefault("featured", False)
        project.setdefault("tagline", project["summary"])
        for key in ("highlights", "problem", "capabilities", "decisions", "limitations", "stack"):
            if not isinstance(project.setdefault(key, []), list):
                raise ContentError(f'{where}: "{key}" must be a list')
        project["links"] = _check_links(project.get("links", []), where)
        for decision in project["decisions"]:
            _need(decision, "title", f"{where}, decisions")
            _need(decision, "decision", f"{where}, decision {decision['title']!r}")
            decision.setdefault("tradeoff", "")
        for group in project["stack"]:
            _need(group, "group", f"{where}, stack")
            _need(group, "items", f"{where}, stack {group['group']!r}")
        if not project.get("stack_summary"):
            flat = [item for group in project["stack"] for item in group["items"]]
            project["stack_summary"] = flat[:8]
        flow = project.setdefault("flow", None)
        if flow is not None:
            _need(flow, "title", f"{where}, flow")
            _need(flow, "steps", f"{where}, flow")

        project["url"] = f"/projects/{slug}/"
        project["diagram_svg"] = ""
        project["diagram_caption"] = ""
        diagram = project.get("diagram")
        if diagram:
            project["diagram_caption"] = diagram.get("caption", "")
            if diagram.get("svg_file"):
                svg_path = ROOT / diagram["svg_file"]
                if not svg_path.is_file():
                    raise ContentError(f"{where}: diagram svg_file {diagram['svg_file']!r} was not found")
                project["diagram_svg"] = Markup(svg_path.read_text(encoding="utf-8"))
            else:
                try:
                    svg, warnings = render_diagram(diagram, f"d-{slug}", f"{title} architecture")
                except DiagramError as exc:
                    raise ContentError(f"{where}, diagram: {exc}")
                project["diagram_svg"] = Markup(svg)
                notes.extend(f"{where}, diagram: {w}" for w in warnings)

    # Featured projects first, otherwise the order they have in the file.
    data["projects"] = sorted(projects, key=lambda p: not p["featured"])
    return data, notes


# --------------------------------------------------------------------------
# Build
# --------------------------------------------------------------------------

def _hashed(src: Path, out_dir: Path) -> str:
    """Copy a file under a name that contains its hash, so it can be cached forever."""
    blob = src.read_bytes()
    digest = hashlib.sha256(blob).hexdigest()[:10]
    name = f"{src.stem}.{digest}{src.suffix}"
    (out_dir / name).write_bytes(blob)
    return f"/assets/{name}"


def _json_ld(obj: dict) -> Markup:
    return Markup(json.dumps(obj, ensure_ascii=False, indent=2).replace("</", "<\\/"))


def build(out: Path) -> list[str]:
    data, notes = load_content()
    site, profile, projects = data["site"], data["profile"], data["projects"]

    if out.exists():
        shutil.rmtree(out)
    (out / "assets" / "fonts").mkdir(parents=True)

    # Files you drop in public/ (resume.pdf and the like) are copied as they are.
    if PUBLIC.is_dir():
        for item in PUBLIC.rglob("*"):
            if item.is_file() and item.name != ".gitkeep":
                target = out / item.relative_to(PUBLIC)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, target)

    for font in sorted((ASSETS / "fonts").glob("*.woff2")):
        shutil.copy2(font, out / "assets" / "fonts" / font.name)
    assets = {
        "css": _hashed(ASSETS / "css" / "site.css", out / "assets"),
        "js": _hashed(ASSETS / "js" / "theme.js", out / "assets"),
    }
    shutil.copy2(ASSETS / "favicon.svg", out / "favicon.svg")
    render_icon(out / "apple-touch-icon.png", 180)
    render_icon(out / "favicon-48.png", 48)

    env = Environment(
        loader=FileSystemLoader(TEMPLATES),
        autoescape=select_autoescape(["html", "xml"]),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["md"] = inline_md
    env.filters["plain"] = plain

    today = dt.date.today()
    base = {
        "site": site, "profile": profile, "projects": projects, "skills": data["skills"],
        "about": data["about"], "contact": data["contact"], "assets": assets, "year": today.year,
    }
    same_as = [link["url"] for link in profile["links"]]

    def write(path: str, template: str, **context: object) -> None:
        target = out / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(env.get_template(template).render(**base, **context), encoding="utf-8")

    # Home page
    render_og(out / "og" / "home.png", profile["name"], plain(profile["statement"]), "", site["host"])
    person = {
        "@context": "https://schema.org",
        "@type": "Person",
        "name": profile["name"],
        "jobTitle": profile["role"],
        "description": site["description"],
        "url": site["url"] + "/",
        "email": "mailto:" + profile["email"],
        "sameAs": same_as,
        "knowsAbout": [item for group in data["skills"][:4] for item in group["items"]],
    }
    if profile["country_code"]:
        person["address"] = {"@type": "PostalAddress", "addressCountry": profile["country_code"]}
    write("index.html", "index.html", page={
        "title": f"{profile['name']} | {profile['role']}",
        "description": site["description"],
        "path": "/",
        "og_type": "website",
        "og_image": "/og/home.png",
        "og_image_alt": f"{profile['name']}. {plain(profile['statement'])}",
        "json_ld": _json_ld(person),
        "is_home": True,
    })

    # One page per project
    for index, project in enumerate(projects):
        slug = project["slug"]
        description = plain(project["tagline"])
        render_og(out / "og" / f"{slug}.png", project["title"], description, profile["name"], site["host"])
        repo = next((l["url"] for l in project["links"] if "github.com" in l["url"]), "")
        code = {
            "@context": "https://schema.org",
            "@type": "SoftwareSourceCode",
            "name": project["title"],
            "description": plain(project["summary"]),
            "url": site["url"] + project["url"],
            "author": {"@type": "Person", "name": profile["name"], "url": site["url"] + "/"},
            "keywords": ", ".join(project["stack_summary"]),
        }
        if repo:
            code["codeRepository"] = repo
        others = [p for p in projects if p is not project]
        write(f"projects/{slug}/index.html", "project.html", project=project,
              next_project=projects[(index + 1) % len(projects)] if others else None,
              page={
                  "title": f"{project['title']} | {profile['name']}",
                  "description": description,
                  "path": project["url"],
                  "og_type": "article",
                  "og_image": f"/og/{slug}.png",
                  "og_image_alt": f"{project['title']}. {description}",
                  "json_ld": _json_ld(code),
                  "is_home": False,
              })

    not_found = {
        "title": f"Page not found | {profile['name']}", "description": site["description"],
        "path": "/404.html", "og_type": "website", "og_image": "/og/home.png",
        "og_image_alt": profile["name"], "json_ld": "", "is_home": False,
    }
    write("404.html", "404.html", page=not_found)

    paths = ["/"] + [p["url"] for p in projects]
    write("sitemap.xml", "sitemap.xml", paths=paths, lastmod=today.isoformat())
    write("robots.txt", "robots.txt")

    notes.insert(0, f"Built {len(paths) + 1} pages into {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}")
    return notes


# --------------------------------------------------------------------------
# Local preview
# --------------------------------------------------------------------------

class _Handler(SimpleHTTPRequestHandler):
    def send_error(self, code, message=None, explain=None):  # serve the real 404 page
        page = Path(self.directory) / "404.html"
        if code == 404 and page.is_file():
            body = page.read_bytes()
            self.send_response(404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().send_error(code, message, explain)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, fmt, *args):
        pass


def _snapshot() -> dict[str, float]:
    stamp = {}
    for folder in WATCHED:
        for path in folder.rglob("*"):
            if path.is_file():
                stamp[str(path)] = path.stat().st_mtime
    return stamp


def _report(notes: list[str]) -> None:
    print(notes[0])
    for note in notes[1:]:
        print(f"  note: {note}")


def serve(out: Path, port: int) -> None:
    server = ThreadingHTTPServer(("127.0.0.1", port), partial(_Handler, directory=str(out)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"Preview at http://localhost:{port}  (Ctrl+C to stop)")
    seen = _snapshot()
    try:
        while True:
            time.sleep(0.7)
            now = _snapshot()
            if now != seen:
                seen = now
                try:
                    _report(build(out))
                except ContentError as exc:
                    print(f"Content error: {exc}")
                except Exception as exc:  # keep the preview alive while a template is half-edited
                    print(f"Build failed: {exc}")
    except KeyboardInterrupt:
        print("\nStopped.")
        server.shutdown()


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the portfolio site.")
    parser.add_argument("--out", default="dist", help="output folder (default: dist)")
    parser.add_argument("--serve", action="store_true", help="serve the site locally and rebuild on change")
    parser.add_argument("--port", type=int, default=8000, help="port for --serve (default: 8000)")
    args = parser.parse_args()
    out = (ROOT / args.out).resolve()
    if out == ROOT or out in ROOT.parents:
        print("Refusing to build there: the output folder is emptied on every build.", file=sys.stderr)
        return 1
    try:
        _report(build(out))
    except ContentError as exc:
        print(f"Content error: {exc}", file=sys.stderr)
        return 1
    if args.serve:
        serve(out, args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
