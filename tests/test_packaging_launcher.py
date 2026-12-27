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


class VerifyApkTest(unittest.TestCase):
    def _apk(self, nested_names):
        import io, tempfile, zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as nested:
            for name in nested_names:
                nested.writestr(name, b"x")
        tmp = tempfile.NamedTemporaryFile(suffix=".apk", delete=False)
        with zipfile.ZipFile(tmp, "w") as outer:
            outer.writestr("assets/chaquopy/app.imy", buf.getvalue())
            outer.writestr("classes.dex", b"x")
        tmp.close()
        self.addCleanup(lambda: Path(tmp.name).unlink(missing_ok=True))
        return tmp.name

    def _verify(self):
        spec = importlib.util.spec_from_file_location(
            "kr_verify_apk", ROOT / "packaging" / "verify_apk.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_nested_chaquopy_contents_accepted(self):
        apk = self._apk(["roomhost.pyc", "kevoroom/server.pyc",
                         "kevoroom/static/index.html",
                         "kevoroom/static/app.js"])
        self.assertEqual(self._verify().missing(apk), [])

    def test_missing_static_named(self):
        apk = self._apk(["roomhost.pyc", "kevoroom/server.pyc"])
        self.assertEqual(self._verify().missing(apk),
                         ["kevoroom/static/index.html",
                          "kevoroom/static/app.js"])
