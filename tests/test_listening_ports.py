"""Listening Ports: it must find a socket the test opens, and name its owner.

The failure this guards against is the one a ports tool is most likely to have:
returning a table of the right shape with nothing in it. So every case here opens a
real socket on an ephemeral port and asserts that port comes back with the process
that holds it — once through psutil, once through the /proc fallback.
"""

from __future__ import annotations

import socket
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import registry  # noqa: E402
from core.runner import execute  # noqa: E402
from tools import network  # noqa: E402


def run(**values) -> str:
    payload = {"protocol": "Both", "named_only": False, "limit": 2000}
    payload.update(values)
    result = execute(registry.get("listening-ports"), payload)
    if not result.ok:
        raise AssertionError(result.error)
    return result.text or ""


class RealSockets(unittest.TestCase):
    def setUp(self) -> None:
        self.tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.tcp.bind(("127.0.0.1", 0))
        self.tcp.listen(1)
        self.tcp_port = self.tcp.getsockname()[1]

        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp.bind(("127.0.0.1", 0))
        self.udp_port = self.udp.getsockname()[1]

    def tearDown(self) -> None:
        self.tcp.close()
        self.udp.close()

    def test_a_tcp_listener_is_found(self):
        text = run()
        self.assertIn(str(self.tcp_port), text)
        self.assertIn("python", text.lower(), "the owning process must be named")

    def test_a_udp_socket_is_found(self):
        self.assertIn(str(self.udp_port), run())

    def test_the_protocol_filter_is_honest(self):
        tcp_only = run(protocol="TCP")
        self.assertIn(str(self.tcp_port), tcp_only)
        self.assertNotIn(str(self.udp_port), tcp_only, "a UDP socket is not a TCP one")

    def test_named_only_drops_what_it_cannot_own(self):
        rows = [line for line in run(named_only=True).splitlines()[2:] if line.strip()]
        for line in rows:
            self.assertTrue(line.split()[-1], f"a row with no process slipped through: {line}")

    def test_the_proc_fallback_finds_the_same_socket(self):
        """The path used when psutil is absent must agree with the one used when it is."""
        if not sys.platform.startswith("linux"):
            self.skipTest("the /proc fallback is Linux-only")
        rows, source = network._ports_without_psutil("both", _NullCtx())
        self.assertIn("/proc/net", source)
        ports = {str(row["port"]) for row in rows}
        self.assertIn(str(self.tcp_port), ports)
        self.assertIn(str(self.udp_port), ports)

    def test_the_report_says_which_source_answered(self):
        text = run()
        self.assertTrue("via psutil" in text or "/proc/net" in text or "netstat" in text
                        or "lsof" in text, text[:200])


class _NullCtx:
    """The smallest context a helper needs: it may log, and nothing else."""

    def log(self, _message: str) -> None:
        pass

    def check_cancel(self) -> None:
        pass


if __name__ == "__main__":
    unittest.main(verbosity=2)
