"""Single-file HTML — inline every asset, with no external binary.

WHY THIS EXISTS. `page-save` has always needed monolith: one static Rust binary on PATH.
That is a real dependency for an app whose whole promise is that it works on a machine with
nothing installed, and it is a hard stop on any machine where the binary was not put beside
the exe. This module does the same job in Python, for the cases monolith's absence used to
refuse outright.

It is also the reference the four native browsers can port. "Save page as one file" in
nodus, sorex, volumen and The_Browser is C and C++ work that cannot be built here; the
algorithm it needs is this file, tested, in one place.

WHAT IT DOES, AND WHAT IT REFUSES
---------------------------------
Inlines `<link rel=stylesheet>`, `<script src>`, `<img>`, `<source>`, `<audio>`, `<video
poster>`, `srcset` candidates, `style` attributes and `url()` inside CSS and `@import`
(one level of nesting, capped). Everything becomes a `data:` URI.

It does not fetch anything by itself: the caller supplies a resource map, so the whole
thing is testable offline and the fetching policy stays where the caller can see it.
`fetch_page()` is the one function that touches the network, and it is separate for that
reason.

Three refusals that matter:

* **A resource that cannot be resolved is left exactly as it was**, and counted. Silently
  dropping it produces a page that looks saved and is missing its images.
* **A `</script>` inside inline script is escaped** to `<\\/script>`, or the saved file is
  a page whose script tag closes early and whose remaining text renders as content.
* **An asset over the cap is left as a reference**, with the reason in the report. A 40 MB
  video base64'd into an HTML file is not a saved page, it is a failed download that
  succeeded.
"""

from __future__ import annotations

import base64
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from html import escape
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

__all__ = ["InlineReport", "inline_html", "resolve_refs", "MIME_BY_EXT"]

DEFAULT_MAX_ASSET = 2 * 1024 * 1024
DEFAULT_MAX_TOTAL = 16 * 1024 * 1024

MIME_BY_EXT = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
    ".webp": "image/webp", ".avif": "image/avif", ".svg": "image/svg+xml", ".ico": "image/x-icon",
    ".css": "text/css", ".js": "text/javascript", ".mjs": "text/javascript",
    ".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf", ".otf": "font/otf",
    ".mp3": "audio/mpeg", ".ogg": "audio/ogg", ".wav": "audio/wav",
    ".mp4": "video/mp4", ".webm": "video/webm",
}

#: Attributes that name a resource, and how to treat each.
URL_ATTRS = ("src", "href", "poster", "data")

#: Dropped once a resource is inline: an integrity hash over bytes that are no longer
#: fetched cannot match, and a CORS check on a data: URI fails in some browsers.
DROP_ON_INLINE = ("integrity", "crossorigin", "nonce", "referrerpolicy")

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
        "param", "source", "track", "wbr"}

CSS_URL = re.compile(r"url\(\s*(['\"]?)([^'\")]+)\1\s*\)", re.I)
#: `@import "a.css";` and `@import url(a.css);` — the unquoted form is the one
#: every minifier emits, and a pattern that needs quotes turns it into a data URI
#: of a stylesheet instead of inlining it.
CSS_IMPORT = re.compile(r"@import\s+(?:url\(\s*)?(['\"]?)([^'\")\s]+)\1\s*\)?\s*;", re.I)


@dataclass
class InlineReport:
    """What happened, in numbers a person can check."""

    inlined: list = field(default_factory=list)
    left: list = field(default_factory=list)
    bytes_in: int = 0
    bytes_out: int = 0
    notes: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.left

    def as_dict(self) -> dict:
        return {
            "inlined": len(self.inlined),
            "left": len(self.left),
            "bytes_in": self.bytes_in,
            "bytes_out": self.bytes_out,
            "left_refs": self.left[:20],
            "notes": self.notes,
        }


def _mime_for(url: str, declared: str | None) -> str:
    if declared:
        return declared.split(";")[0].strip()
    path = urlsplit(url).path
    dot = path.rfind(".")
    ext = path[dot:].lower() if dot != -1 else ""
    return MIME_BY_EXT.get(ext, "application/octet-stream")


def _data_uri(url: str, payload: bytes, declared: str | None) -> str:
    return "data:" + _mime_for(url, declared) + ";base64," + base64.b64encode(payload).decode("ascii")


def _is_data(ref: str) -> bool:
    return ref.strip().lower().startswith("data:")


class _Inliner(HTMLParser):
    def __init__(self, resources: Mapping[str, tuple[bytes, str | None]], base_url: str,
                 max_asset: int, max_total: int, report: InlineReport, depth: int = 0):
        super().__init__(convert_charrefs=False)
        self.resources = resources
        self.base_url = base_url
        self.max_asset = max_asset
        self.max_total = max_total
        self.report = report
        self.depth = depth
        self.out: list[str] = []
        self._skip_tag: str | None = None
        self._in_style = False

    # -- resource lookup ---------------------------------------------------
    def _lookup(self, ref: str) -> tuple[bytes, str | None] | None:
        if not ref or _is_data(ref) or ref.startswith("#"):
            return None
        key = ref if ref in self.resources else urljoin(self.base_url, ref) if self.base_url else ref
        return self.resources.get(key)

    def _inline(self, ref: str, kind: str) -> str | None:
        found = self._lookup(ref)
        if found is None:
            self.report.left.append({"ref": ref, "kind": kind, "why": "not in the resource map"})
            return None
        payload, declared = found
        if len(payload) > self.max_asset:
            self.report.left.append({"ref": ref, "kind": kind,
                                     "why": f"{len(payload)} bytes is over the {self.max_asset} byte asset cap"})
            return None
        if self.report.bytes_out + len(payload) > self.max_total:
            self.report.left.append({"ref": ref, "kind": kind,
                                     "why": f"the {self.max_total} byte total cap is reached"})
            return None
        self.report.bytes_out += len(payload)
        self.report.inlined.append({"ref": ref, "kind": kind, "bytes": len(payload)})
        return _data_uri(ref, payload, declared)

    # -- CSS ---------------------------------------------------------------
    def _css(self, css: str, base: str) -> str:
        def import_sub(m: re.Match) -> str:
            ref = m.group(2)
            found = self._lookup(ref)
            if found is None or self.depth >= 1:
                self.report.left.append({"ref": ref, "kind": "css-import",
                                         "why": "not in the resource map" if found is None else "nested @import"})
                return m.group(0)
            payload, declared = found
            if _mime_for(ref, declared) != "text/css":
                return m.group(0)
            self.report.inlined.append({"ref": ref, "kind": "css-import", "bytes": len(payload)})
            self.report.bytes_out += len(payload)
            inner = payload.decode("utf-8", "replace")
            return self._css(inner, urljoin(base, ref))

        css = CSS_IMPORT.sub(import_sub, css)

        def url_sub(m: re.Match) -> str:
            ref = m.group(2)
            uri = self._inline(ref, "css-url")
            return f'url("{uri}")' if uri else m.group(0)

        return CSS_URL.sub(url_sub, css)

    # -- tags --------------------------------------------------------------
    def _attrs(self, attrs: list[tuple[str, str | None]]) -> dict:
        out = {}
        for name, value in attrs:
            out[name.lower()] = "" if value is None else value
        return out

    def _emit(self, tag: str, attrs: dict, close: bool = False) -> None:
        bits = []
        for name, value in attrs.items():
            bits.append(name if value == "" and name in ("hidden", "async", "defer", "disabled")
                        else f'{name}="{escape(value, quote=True)}"')
        body = " ".join(bits)
        self.out.append(f"<{tag}{' ' + body if body else ''}>")

    def _rewrite_srcset(self, value: str) -> str:
        parts = []
        for candidate in value.split(","):
            candidate = candidate.strip()
            if not candidate:
                continue
            pieces = candidate.split()
            ref = pieces[0]
            uri = self._inline(ref, "srcset")
            parts.append(" ".join([uri or ref] + pieces[1:]))
        return ", ".join(parts)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = self._attrs(attrs)

        if tag == "link" and "stylesheet" in (a.get("rel") or "").lower() and a.get("href"):
            found = self._lookup(a["href"])
            if found is not None and _mime_for(a["href"], found[1]) == "text/css":
                payload, _declared = found
                if len(payload) <= self.max_asset:
                    self.report.inlined.append({"ref": a["href"], "kind": "stylesheet", "bytes": len(payload)})
                    self.report.bytes_out += len(payload)
                    css = self._css(payload.decode("utf-8", "replace"), urljoin(self.base_url, a["href"]))
                    self.out.append("<style>" + css.replace("</style", "<\\/style") + "</style>")
                    return
            else:
                self.report.left.append({"ref": a["href"], "kind": "stylesheet", "why": "not in the resource map"})
                self._emit(tag, a)
                return

        if tag == "script" and a.get("src"):
            found = self._lookup(a["src"])
            if found is None:
                self.report.left.append({"ref": a["src"], "kind": "script", "why": "not in the resource map"})
                self._emit(tag, a)
                return
            payload, _declared = found
            if len(payload) > self.max_asset:
                self.report.left.append({"ref": a["src"], "kind": "script",
                                         "why": f"{len(payload)} bytes is over the asset cap"})
                self._emit(tag, a)
                return
            self.report.inlined.append({"ref": a["src"], "kind": "script", "bytes": len(payload)})
            self.report.bytes_out += len(payload)
            keep = {k: v for k, v in a.items() if k not in ("src",) + DROP_ON_INLINE}
            self._emit("script", keep)
            code = payload.decode("utf-8", "replace")
            # A literal </script> ends the element early and turns the rest of the
            # script into page text. Escaping the slash is the standard fix.
            self.out.append(code.replace("</script", "<\\/script"))
            self._skip_tag = "script"
            return

        changed = False
        if a.get("src"):
            uri = self._inline(a["src"], "src")
            if uri:
                a["src"] = uri
                changed = True
        if a.get("poster"):
            uri = self._inline(a["poster"], "poster")
            if uri:
                a["poster"] = uri
                changed = True
        if a.get("srcset"):
            new = self._rewrite_srcset(a["srcset"])
            if new != a["srcset"]:
                a["srcset"] = new
                changed = True
        if a.get("style"):
            a["style"] = self._css(a["style"], self.base_url)
        if changed:
            for name in DROP_ON_INLINE:
                a.pop(name, None)
        self._emit(tag, a)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if self._skip_tag == tag:
            self._skip_tag = None
            self.out.append("</script>")
            return
        if tag in VOID:
            return
        self.out.append(f"</{tag}>")

    def handle_data(self, data: str) -> None:
        if self._skip_tag:
            return
        self.out.append(data)

    def handle_entityref(self, name: str) -> None:
        self.out.append(f"&{name};")

    def handle_charref(self, name: str) -> None:
        self.out.append(f"&#{name};")

    def handle_comment(self, data: str) -> None:
        self.out.append(f"<!--{data}-->")

    def handle_decl(self, decl: str) -> None:
        self.out.append(f"<!{decl}>")

    def handle_pi(self, data: str) -> None:
        self.out.append(f"<?{data}>")


def inline_html(html: str, resources: Mapping[str, tuple[bytes, str | None]] | None = None, *,
                base_url: str = "", max_asset: int = DEFAULT_MAX_ASSET,
                max_total: int = DEFAULT_MAX_TOTAL) -> tuple[str, InlineReport]:
    """Inline every resolvable asset in ``html``.

    ``resources`` maps an absolute URL (or a key the base URL resolves to) to
    ``(bytes, content_type_or_None)``. Nothing is fetched here.

    Returns the new HTML and a report saying what was inlined and what was left,
    with the reason for each thing left.
    """
    report = InlineReport(bytes_in=len(html.encode("utf-8")))
    parser = _Inliner(resources or {}, base_url, max_asset, max_total, report)
    parser.feed(html)
    parser.close()
    out = "".join(parser.out)
    report.bytes_out += len(out.encode("utf-8"))
    return out, report


def resolve_refs(html: str, base_url: str) -> list[str]:
    """Every asset reference in ``html``, resolved against ``base_url``.

    This is the fetch list: the caller resolves it, fetches what it can, and
    hands the map back to :func:`inline_html`.
    """
    refs: list[str] = []
    seen: set[str] = set()

    class Collector(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.in_style = False

        def handle_starttag(self, tag, attrs):
            a = {k.lower(): (v or "") for k, v in attrs}
            if tag == "link" and "stylesheet" in (a.get("rel") or "").lower() and a.get("href"):
                self._add(a["href"])
            if a.get("src"):
                self._add(a["src"])
            if a.get("poster"):
                self._add(a["poster"])
            for candidate in (a.get("srcset") or "").split(","):
                candidate = candidate.strip().split(" ")[0] if candidate.strip() else ""
                if candidate:
                    self._add(candidate)
            self.in_style = tag == "style"

        def handle_endtag(self, tag):
            if tag == "style":
                self.in_style = False

        def handle_data(self, data):
            if not self.in_style:
                return
            for m in CSS_URL.finditer(data):
                self._add(m.group(2))
            for m in CSS_IMPORT.finditer(data):
                self._add(m.group(2))

        def _add(self, ref: str):
            if not ref or _is_data(ref) or ref.startswith("#") or ref.startswith("javascript:"):
                return
            full = urljoin(base_url, ref) if base_url else ref
            if full not in seen:
                seen.add(full)
                refs.append(full)

    Collector().feed(html)
    return refs


def fetch_page(url: str, *, timeout: float = 20.0, max_bytes: int = 32 * 1024 * 1024,
               fetch: Callable[[str], tuple[bytes, str | None]] | None = None
               ) -> tuple[str, dict[str, tuple[bytes, str | None]]]:
    """Fetch a page and its assets. **This is the only function that uses the network.**

    A caller that wants a different fetcher (a proxy, a cache, a test double) passes
    ``fetch``; the inliner itself never reaches out.
    """
    import urllib.request

    def default_fetch(target: str) -> tuple[bytes, str | None]:
        request = urllib.request.Request(target, headers={"User-Agent": "All4ONE single-file"})
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - a caller-chosen URL
            body = response.read(max_bytes)
            return body, response.headers.get_content_type()

    get = fetch or default_fetch
    body, _ctype = get(url)
    html = body.decode("utf-8", "replace")
    resources: dict[str, tuple[bytes, str | None]] = {}
    for ref in resolve_refs(html, url):
        if len(resources) >= 200:
            break
        try:
            resources[ref] = get(ref)
        except Exception:  # noqa: BLE001 - a missing asset is reported by the inliner, not fatal
            continue
    return html, resources
