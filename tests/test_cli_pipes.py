import io
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from wowcli import cli, session
from wowcli.__main__ import configure_pipes


ROOT = Path(__file__).resolve().parents[1]


class CliPipeTests(unittest.TestCase):
    def test_default_pipe_encoding_and_explicit_override(self):
        for override in (None, "gbk"):
            env = os.environ.copy()
            env.pop("PYTHONIOENCODING", None)
            if override:
                env["PYTHONIOENCODING"] = override
            result = subprocess.run(
                [sys.executable, "-B", "-m", "wowcli", "help", "docs", "运行示例"],
                cwd=ROOT, env=env, capture_output=True, check=True, timeout=20,
            )
            self.assertIn("plugins_local/README.md#运行示例", result.stdout.decode(override or "utf-8"))

    def test_pipe_accepts_bom_unicode_and_skips_invalid_line(self):
        raw = ('\ufeff{"id":"界面","command":"help docs 运行示例"}\n'.encode()
               + b"say \xff\n" + b'{"command":"say \\ud800"}\n' + b"state\nexit\n")
        pending = queue.Queue()
        with io.TextIOWrapper(io.BytesIO(raw), encoding="cp1252") as stdin, \
                io.TextIOWrapper(io.BytesIO(), encoding="cp1252") as stdout, \
                io.TextIOWrapper(io.BytesIO(), encoding="cp1252") as stderr:
            with patch.dict(os.environ, PYTHONIOENCODING=""), \
                    patch.multiple(sys, stdin=stdin, stdout=stdout, stderr=stderr):
                configure_pipes()
                session._read_commands(stdin, pending, lambda: 8)
                print("角色 · 示例", file=stdout, flush=True)
                print("错误", file=stderr, flush=True)
            self.assertEqual(stdout.buffer.getvalue().decode().strip(), "角色 · 示例")
            self.assertEqual(stderr.buffer.getvalue().decode().strip(), "错误")
        self.assertEqual(pending.get_nowait(), ("界面", "help docs 运行示例", None, 8))
        for number in (2, 3):
            row = pending.get_nowait()
            self.assertEqual(row[:2], (number, None))
            self.assertIn("UTF-8", row[2])
        self.assertEqual(pending.get_nowait(), (4, "state", None, 8))
        self.assertEqual(pending.get_nowait(), (5, "exit", None, 8))

    def test_strict_stream_decode_error_finishes_the_reader(self):
        pending = queue.Queue()
        with io.TextIOWrapper(io.BytesIO(b"say \xff\n"), encoding="utf-8") as stream:
            session._read_commands(stream, pending, lambda: 0)
        self.assertIn("decode", pending.get_nowait()[2])
        self.assertIsNone(pending.get_nowait())

    def test_config_accepts_utf8_with_or_without_bom(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "local.json"
            for encoding in ("utf-8", "utf-8-sig"):
                path.write_text('{"char":"流云"}', encoding=encoding)
                with patch.dict(os.environ, WOWCLI_CONFIG=str(path)):
                    self.assertEqual(cli._load_local_defaults(), {"char": "流云"})
