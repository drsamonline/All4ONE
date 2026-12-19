"""Tests for tools/single_file.py — the inliner, offline, with a resource map.

Every case is a failure that a "saved page" gets wrong in practice: a script that
closes its own tag, an asset silently dropped, an integrity hash left over bytes that
are no longer fetched, a srcset where only the first candidate was rewritten.
"""

from __future__ import annotations

import base64
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.single_file import inline_html, resolve_refs  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 16
CSS = b"body{background:url(bg.png)} @import url(more.css);"
MORE = b"p{color:red}"
JS = b'var s = "</script>"; var t = 1;'


def data_uri(payload: bytes, mime: str) -> str:
    return "data:" + mime + ";base64," + base64.b64encode(payload).decode()


BASE = "https://example.org/dir/"
RES = {
    BASE + "style.css": (CSS, "text/css"),
    BASE + "more.css": (MORE, "text/css"),
    BASE + "bg.png": (PNG, "image/png"),
    BASE + "app.js": (JS, "text/javascript"),
    BASE + "pic.png": (PNG, "image/png"),
    BASE + "wide.png": (PNG, "image/png"),
}


def test_a_stylesheet_link_becomes_a_style_element():
    html = '<html><head><link rel="stylesheet" href="style.css"></head></html>'
    out, report = inline_html(html, RES, base_url=BASE)
    assert "<style>" in out and "background" in out
    assert "<link" not in out
    assert report.ok
    kinds = [i["kind"] for i in report.inlined]
    assert kinds[0] == "stylesheet"
    assert "css-url" in kinds and "css-import" in kinds


def test_a_css_url_becomes_a_data_uri():
    out, _ = inline_html('<link rel="stylesheet" href="style.css">', RES, base_url=BASE)
    assert data_uri(PNG, "image/png") in out
    assert "url(bg.png)" not in out


def test_an_import_is_followed_one_level():
    out, report = inline_html('<link rel="stylesheet" href="style.css">', RES, base_url=BASE)
    assert "p{color:red}" in out
    assert any(i["kind"] == "css-import" for i in report.inlined)


def test_a_script_is_inlined_and_its_closing_tag_escaped():
    out, report = inline_html('<script src="app.js"></script>', RES, base_url=BASE)
    assert "<\\/script>" in out, "a literal </script> inside the code must be escaped"
    assert out.count("</script>") == 1, "exactly one closing tag, the element's own"
    assert "var t = 1;" in out
    assert report.ok


def test_an_image_becomes_a_data_uri():
    out, _ = inline_html('<img src="pic.png" alt="x">', RES, base_url=BASE)
    assert data_uri(PNG, "image/png") in out
    assert 'alt="x"' in out


def test_every_srcset_candidate_is_rewritten():
    out, _ = inline_html('<img srcset="pic.png 1x, wide.png 2x">', RES, base_url=BASE)
    assert "pic.png" not in out and "wide.png" not in out
    assert out.count("data:image/png;base64,") == 2
    assert "1x" in out and "2x" in out


def test_a_missing_asset_is_left_and_reported():
    out, report = inline_html('<img src="gone.png">', RES, base_url=BASE)
    assert 'src="gone.png"' in out
    assert not report.ok
    assert report.left[0]["ref"] == "gone.png"
    assert "not in the resource map" in report.left[0]["why"]


def test_integrity_and_crossorigin_are_dropped_once_inlined():
    out, _ = inline_html(
        '<link rel="stylesheet" href="style.css" integrity="sha384-x" crossorigin="anonymous">',
        RES, base_url=BASE)
    assert "integrity" not in out and "crossorigin" not in out


def test_integrity_survives_when_the_asset_was_not_inlined():
    out, _ = inline_html('<script src="gone.js" integrity="sha384-x"></script>', RES, base_url=BASE)
    assert 'integrity="sha384-x"' in out


def test_an_existing_data_uri_is_untouched():
    html = '<img src="data:image/gif;base64,R0lGODlhAQABAAAAACw=">'
    out, report = inline_html(html, RES, base_url=BASE)
    assert "data:image/gif;base64,R0lGODlhAQABAAAAACw=" in out
    assert report.inlined == []


def test_an_oversized_asset_is_left_with_the_reason():
    out, report = inline_html('<img src="pic.png">', RES, base_url=BASE, max_asset=4)
    assert 'src="pic.png"' in out
    assert "asset cap" in report.left[0]["why"]


def test_the_total_cap_stops_further_inlining():
    html = '<img src="pic.png"><img src="wide.png">'
    out, report = inline_html(html, RES, base_url=BASE, max_total=len(PNG) + 10)
    assert out.count("data:image/png") == 1
    assert any("total cap" in item["why"] for item in report.left)


def test_text_and_structure_survive():
    html = "<!DOCTYPE html><html><head><title>T</title></head><body><p class='x'>hello &amp; bye</p></body></html>"
    out, _ = inline_html(html, RES, base_url=BASE)
    assert "<!DOCTYPE html>" in out
    assert "<title>T</title>" in out
    assert "hello &amp; bye" in out
    assert 'class="x"' in out


def test_an_inline_style_attribute_is_processed():
    out, _ = inline_html('<div style="background:url(bg.png)"></div>', RES, base_url=BASE)
    assert data_uri(PNG, "image/png") in out


def test_the_same_input_gives_the_same_output():
    html = '<link rel="stylesheet" href="style.css"><img src="pic.png">'
    assert inline_html(html, RES, base_url=BASE)[0] == inline_html(html, RES, base_url=BASE)[0]


def test_resolve_refs_lists_what_to_fetch():
    html = ('<link rel="stylesheet" href="style.css">'
            '<img src="pic.png" srcset="wide.png 2x">'
            '<script src="app.js"></script>')
    refs = resolve_refs(html, BASE)
    assert refs == [BASE + "style.css", BASE + "pic.png", BASE + "wide.png", BASE + "app.js"]


def test_resolve_refs_skips_data_and_fragment_refs():
    html = '<img src="data:image/gif;base64,AA"><a href="#top">x</a><img src="pic.png">'
    assert resolve_refs(html, BASE) == [BASE + "pic.png"]


def test_relative_and_absolute_refs_both_resolve():
    resources = {"https://cdn.example.net/lib.js": (b"var x=1;", "text/javascript")}
    out, report = inline_html('<script src="https://cdn.example.net/lib.js"></script>',
                              resources, base_url=BASE)
    assert "var x=1;" in out and report.ok


# ---------------------------------------------------------------- confinement

def test_a_local_page_cannot_inline_a_file_outside_its_tree(tmp_path):
    """A saved page must not become a way to read /etc/passwd into an attachment."""
    from tools.web import _inline_local

    page = tmp_path / "page.html"
    (tmp_path / "pic.png").write_bytes(PNG)
    page.write_text('<img src="../../etc/passwd"><img src="pic.png">', encoding="utf-8")

    out, report = _inline_local(page)
    assert "root:" not in out, "a file above the page's directory was read"
    assert data_uri(PNG, "image/png") in out
    assert any("passwd" in item["ref"] for item in report.left)


def test_a_local_page_inlines_its_own_siblings(tmp_path):
    from tools.web import _inline_local

    (tmp_path / "s.css").write_text("h1{color:teal}", encoding="utf-8")
    (tmp_path / "a.js").write_text("var x=1;", encoding="utf-8")
    (tmp_path / "pic.png").write_bytes(PNG)
    page = tmp_path / "page.html"
    page.write_text('<link rel="stylesheet" href="s.css"><img src="pic.png">'
                    '<script src="a.js"></script>', encoding="utf-8")

    out, report = _inline_local(page)
    assert report.ok, report.left
    assert "h1{color:teal}" in out and "var x=1;" in out and data_uri(PNG, "image/png") in out


# ------------------------------------------------------------------- runner
# The house style is `python tests/test_x.py`, so this file runs both ways: pytest
# collects the functions, and the runner below gives a plain exit code in CI.

def _run_all() -> int:
    import inspect
    import tempfile
    import traceback

    passed = failed = 0
    for name, fn in sorted(globals().items()):
        if not name.startswith("test_") or not callable(fn):
            continue
        kwargs = {}
        if "tmp_path" in inspect.signature(fn).parameters:
            kwargs["tmp_path"] = Path(tempfile.mkdtemp(prefix="single-file-"))
        try:
            fn(**kwargs)
            passed += 1
            print("ok   " + name)
        except Exception:  # noqa: BLE001 - a failing test is the point
            failed += 1
            print("FAIL " + name)
            traceback.print_exc()
    print(f"\n{passed} passed, {failed} failed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(_run_all())
