"""Web — capture a page as one self-contained HTML file.

WHY THIS TOOL EXISTS. The estate is offline-first, and the web is the one thing that is
not. A saved page is how a URL becomes an artefact you own: one file, every asset inlined,
no CDN, no font server, no JavaScript that phones home. That is the same promise the rest
of this catalogue makes, applied to something that was fetched once.

It runs monolith (github.com/Y2Z/monolith), a single Rust binary that inlines CSS, JS,
images and fonts and rewrites CSP so the result actually opens offline.

TWO INPUTS, ONE TOOL. A URL is the common case. A local .html file is the offline case:
it inlines the assets sitting next to the file, which is what you want when a page was
already saved badly and the CSS is a sibling folder.
"""

from __future__ import annotations

from pathlib import Path

from core.tool import F, ToolError, tool

from ._util import human_size, out_path, report_table, run_command, which
from .single_file import inline_html, resolve_refs

HTML_FILTER = "HTML page (*.html *.htm)"


def _inline_local(source: Path, max_bytes: int = 8 * 1024 * 1024) -> tuple[str, dict]:
    """Inline a local page's own assets, confined to its directory tree.

    Confined on purpose: a page that names `../../.ssh/id_rsa` must not put it in the
    saved file. The rule is the directory the page sits in, and nothing above it.
    """
    root = source.parent.resolve()
    html = source.read_text(encoding="utf-8", errors="replace")
    base = root.as_uri() + "/"
    resources: dict[str, tuple[bytes, str | None]] = {}
    skipped: list[str] = []
    for ref in resolve_refs(html, base):
        if not ref.startswith("file:"):
            skipped.append(ref)
            continue
        try:
            candidate = Path(ref[5:]).resolve()
        except (OSError, ValueError):
            skipped.append(ref)
            continue
        if root not in candidate.parents and candidate.parent != root:
            skipped.append(ref)
            continue
        try:
            if candidate.stat().st_size > max_bytes:
                skipped.append(ref)
                continue
            resources[ref] = (candidate.read_bytes(), None)
        except OSError:
            skipped.append(ref)
    return inline_html(html, resources, base_url=base)


def _monolith() -> str:
    exe = which("monolith") or which("monolith.exe")
    if not exe:
        raise ToolError(
            "monolith is not on PATH — it is one static binary: "
            "github.com/Y2Z/monolith/releases. Put it next to All4ONE.exe and reopen.")
    return exe


def _is_url(source: str) -> bool:
    low = source.lower()
    return low.startswith(("http://", "https://"))


def _default_name(source: str) -> str:
    """A filename that says where the page came from, never just `page.html`."""
    if _is_url(source):
        from urllib.parse import urlsplit
        parts = urlsplit(source)
        slug = (parts.netloc + parts.path).strip("/").replace("/", "-") or "page"
        slug = "".join(c if c.isalnum() or c in "-._" else "-" for c in slug)[:80]
        return slug + ".html"
    return Path(source).stem + "_saved.html"


@tool(
    id="page-save",
    name="Save a Page as One File",
    category="Network",
    summary="Fetch a page (or take a local HTML file) and inline every asset into a single "
            "self-contained .html that opens offline — no CDN, no font server, no scripts "
            "reaching out.",
    keywords="save page html offline monolith archive inline assets snapshot capture web",
    fields=[
        F.text("source", "Page URL or local HTML file",
               placeholder="https://example.com/article",
               help="A URL needs a network connection. A local .html file works offline "
                    "and inlines the assets sitting beside it.",
               required=True),
        F.save("out", "Save as", filters="HTML file (*.html)"),
    ],
)
def page_save(v, ctx):
    source = (v.get("source") or "").strip().strip('"')
    if not source:
        raise ToolError("Give a URL or pick a local HTML file")

    target = out_path(v.get("out"), _default_name(source))

    # No monolith: inline in Python. The app promises to work on a machine with nothing
    # installed, and until 2026-12-16 this tool refused outright without a Rust binary.
    try:
        exe = _monolith()
    except ToolError:
        return _page_save_without_monolith(source, target, ctx)

    # --isolate keeps the page's own CSP from breaking the inlined copy; without it a
    # strict CSP in the source page can leave the saved file with images that never load.
    args = [exe, "--isolate", "--no-audio", "--no-video", source, "-o", str(target)]
    if not _is_url(source):
        local = Path(source)
        if not local.exists():
            raise ToolError(f"File not found: {source}")
        args = [exe, "--isolate", str(local), "-o", str(target)]

    code, out, err = run_command(args, ctx=ctx, timeout=180)
    if code != 0 or not target.exists():
        detail = (err or out or "").strip().splitlines()
        raise ToolError(f"monolith failed: {detail[-1] if detail else code}")

    size = target.stat().st_size
    ctx.output(str(target))
    ctx.log(report_table(
        [{"field": "Saved", "value": str(target)},
         {"field": "Size", "value": human_size(size)},
         {"field": "Source", "value": source},
         {"field": "Assets", "value": "inlined — opens with no network"}],
        ["field", "value"]))
    return {"saved": str(target), "bytes": size, "size": human_size(size),
            "source": source, "offline": True}


def _page_save_without_monolith(source: str, target: Path, ctx) -> dict:
    """The fallback path: inline in Python, and say which engine did the work."""
    from .single_file import fetch_page

    if _is_url(source):
        html, resources = fetch_page(source)
        out, report = inline_html(html, resources, base_url=source)
    else:
        local = Path(source)
        if not local.exists():
            raise ToolError(f"File not found: {source}")
        out, report = _inline_local(local)

    target.write_text(out, encoding="utf-8")
    size = target.stat().st_size
    ctx.output(str(target))
    ctx.log(report_table(
        [{"field": "Saved", "value": str(target)},
         {"field": "Size", "value": human_size(size)},
         {"field": "Source", "value": source},
         {"field": "Engine", "value": "built-in inliner (monolith not on PATH)"},
         {"field": "Assets", "value": f"{len(report.inlined)} inlined, {len(report.left)} left"}],
        ["field", "value"]))
    if report.left:
        ctx.log("Left as references: " + ", ".join(item["ref"] for item in report.left[:5]) +
                (" …" if len(report.left) > 5 else ""))
    return {"saved": str(target), "bytes": size, "size": human_size(size), "source": source,
            "offline": not report.left, "engine": "built-in", "inlined": len(report.inlined),
            "left": len(report.left)}
