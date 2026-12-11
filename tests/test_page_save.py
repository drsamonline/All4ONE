"""page-save: the tool that turns a page into a file you own.

The sweep (tests/sweep.py) skips the Network category, so this tool gets its own tests.
Two of them matter more than the happy path: a missing monolith must say how to fix it,
and a missing input file must fail before anything is written.
"""

from __future__ import annotations

import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import registry  # noqa: E402
from core.runner import execute  # noqa: E402


def tool():
    t = registry.get("page-save")
    assert t is not None, "page-save is not registered"
    return t


def test_registered_with_the_two_fields_it_needs():
    t = tool()
    keys = [f.key for f in t.fields]
    assert keys == ["source", "out"]
    assert t.category == "Network"


def test_missing_monolith_names_the_fix():
    t = tool()
    with mock.patch("tools.web.which", return_value=None):
        res = execute(t, {"source": "/tmp/whatever.html", "out": "/tmp/x.html"})
    assert not res.ok, "a missing binary must not look like a success"
    assert "monolith is not on PATH" in res.error
    assert "Y2Z/monolith" in res.error


def test_missing_input_file_fails_before_running_monolith(tmp_path):
    t = tool()
    with mock.patch("tools.web.which", return_value="/usr/bin/monolith"):
        with mock.patch("tools.web.run_command") as run:
            res = execute(t, {"source": str(tmp_path / "nope.html"), "out": str(tmp_path / "o.html")})
    assert not res.ok
    assert "File not found" in res.error
    run.assert_not_called()


def test_local_file_is_captured_and_reported(tmp_path):
    """A stub monolith writes the output; the tool must report it and mark it offline."""
    t = tool()
    src = tmp_path / "page.html"
    src.write_text("<html><body>hello</body></html>")
    out = tmp_path / "out" / "page.html"
    out.parent.mkdir()

    def fake_run(args, cwd=None, timeout=120, ctx=None):
        Path(args[-1]).write_text("<!-- inlined --><html></html>")
        return 0, "", ""

    with mock.patch("tools.web.which", return_value="/usr/bin/monolith"), \
         mock.patch("tools.web.run_command", side_effect=fake_run) as run:
        res = execute(t, {"source": str(src), "out": str(out)})

    assert res.ok, res.text
    assert out.exists()
    assert res.outputs and res.outputs[0].endswith("page.html")
    argv = run.call_args[0][0]
    assert "--isolate" in argv, "the CSP fix must stay in the argv"
    assert str(src) in argv


def test_url_gets_a_filename_that_says_where_it_came_from():
    from tools.web import _default_name
    assert _default_name("https://example.com/articles/one") == "example.com-articles-one.html"
    assert _default_name("/tmp/notes.html") == "notes_saved.html"
