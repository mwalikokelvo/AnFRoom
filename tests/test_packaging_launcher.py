"""Packaging launcher: data dir + free-port logic (no server start)."""
import importlib.util
import socket
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location(
    "kr_launcher", ROOT / "packaging" / "launcher.py")
launcher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(launcher)


class LauncherTest(unittest.TestCase):
    def test_data_dir_is_per_user_and_named(self):
        folder = launcher.data_dir()
        self.assertIn("kevoroom", str(folder).lower())
        self.assertTrue(folder.is_absolute())

    def test_free_port_skips_taken_port(self):
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            taken.listen(1)
            port = taken.getsockname()[1]
            chosen = launcher.free_port(port)
            self.assertNotEqual(chosen, port)
            self.assertGreater(chosen, port)

    def test_version_flag(self):
        self.assertEqual(launcher.main(["--version"]), 0)


if __name__ == "__main__":
    unittest.main()
