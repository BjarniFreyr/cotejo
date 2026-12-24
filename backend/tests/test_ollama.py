"""Opening Ollama with the program, and closing the one that was opened here. The Ollama is a small server made for the test."""

import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import httpx

from app import db
from app.services import llm_provider, ollama
from tests.test_api import client

FAKE = """
import os, subprocess, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
class Answer(BaseHTTPRequestHandler):
    def do_GET(self):
        body = str(model.pid).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *_): pass
host, port = os.environ["OLLAMA_HOST"].split(":")
server = HTTPServer((host, int(port)), Answer)
model = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])  # as the one that holds a model
server.serve_forever()
"""
# A program that opens it and is ended from outside, as when its window is closed.
OPENER = """
import sys, time
from app.services import ollama
ollama.command = lambda: [sys.executable, sys.argv[1]]
print(ollama.open_at(sys.argv[2]), flush=True)
time.sleep(120)
"""


def is_open(base: str) -> bool:
    try:
        httpx.get(base, timeout=2, trust_env=False)
        return True
    except httpx.HTTPError:
        return False


def is_running(pid: int) -> bool:
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    return f'"{pid}"' in subprocess.run(["tasklist", "/fi", f"PID eq {pid}", "/fo", "csv", "/nh"], capture_output=True, text=True).stdout


class TestOpening(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.fake = Path(folder.name, "fake.py")
        self.fake.write_text(FAKE, encoding="utf-8")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.base = f"http://127.0.0.1:{s.getsockname()[1]}"
        self.command = mock.patch.object(ollama, "command", mock.Mock(return_value=[sys.executable, str(self.fake)])).start()
        self.addCleanup(mock.patch.stopall)
        self.addCleanup(ollama._closing.clear)
        self.addCleanup(ollama.stop)

    def gone(self, pid: int) -> bool:
        until = time.monotonic() + 10
        while (running := is_running(pid)) and time.monotonic() < until:
            time.sleep(0.2)
        return not running and not is_open(self.base)

    def test_opens_once_and_closes_all_it_opened(self):
        self.assertTrue(ollama.open_at(self.base))
        self.assertTrue(ollama.open_at(self.base))
        self.assertEqual(self.command.call_count, 1)
        model = int(httpx.get(self.base, trust_env=False).text)
        self.assertTrue(is_running(model))
        ollama.stop()
        self.assertTrue(self.gone(model))
        self.assertFalse(ollama.open_at(self.base), "the program is closing")

    def test_one_that_was_open_stays_open(self):
        other = subprocess.Popen([sys.executable, str(self.fake)], env={**os.environ, "OLLAMA_HOST": self.base.removeprefix("http://")})
        try:
            while not is_open(self.base):
                time.sleep(0.1)
            model = int(httpx.get(self.base, trust_env=False).text)
            self.assertTrue(ollama.open_at(self.base))
            ollama.stop()
            self.assertTrue(is_open(self.base))
            self.command.assert_not_called()
            os.kill(model, 9)
        finally:
            other.kill()
            other.wait()

    @unittest.skipUnless(sys.platform == "win32", "the job is of Windows")
    def test_goes_with_a_program_that_is_ended_from_outside(self):
        program = subprocess.Popen([sys._base_executable, "-c", OPENER, str(self.fake), self.base], stdout=subprocess.PIPE, text=True, env={**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p) + os.pathsep + os.getcwd()})
        with program:
            self.assertEqual(program.stdout.readline().strip(), "True")
            model = int(httpx.get(self.base, trust_env=False).text)
            program.kill()
        self.assertTrue(self.gone(model))

    @unittest.skipUnless(sys.platform == "win32", "the registry is of Windows")
    def test_its_variables_are_read_again(self):
        import winreg

        said = [("OLLAMA_MODELS", r"%SYSTEMDRIVE%\\modelos", 2), ("Path", "x", 1), ("ollama_host", "0.0.0.0", 1)]
        with mock.patch.object(winreg, "QueryInfoKey", return_value=(0, 3, 0)), mock.patch.object(winreg, "EnumValue", side_effect=lambda _, i: said[i]), mock.patch.dict(os.environ):
            os.environ.pop("OLLAMA_MODELS", None)
            env = ollama._environment(self.base)
            self.assertEqual((env["OLLAMA_MODELS"], f"http://{env['OLLAMA_HOST']}"), (os.path.expandvars(r"%SYSTEMDRIVE%\\modelos"), self.base))
            self.assertNotEqual(env.get("PATH"), "x")
            os.environ["OLLAMA_MODELS"] = "daqui"
            self.assertEqual(ollama._environment(self.base)["OLLAMA_MODELS"], "daqui")

    def test_what_does_not_open(self):
        self.command.return_value = []
        self.assertFalse(ollama.open_at(self.base))
        self.command.return_value = [sys.executable, "-c", "raise SystemExit(1)"]
        self.assertFalse(ollama.open_at(self.base))

    def test_only_when_asked_and_when_something_uses_it(self):
        cfg = {**llm_provider.DEFAULTS, "ollama_base_url": self.base}
        with mock.patch.object(ollama, "open_at", return_value=True) as opened:
            for more in ({}, {"ollama_start": "1"}, {"translator": "ollama"}, {"ollama_start": "1", "translator": "deepl"}, {"ollama_start": "1", "llm_provider": "ollama"}):
                self.assertFalse(llm_provider.wake({**cfg, **more}), more)
            opened.assert_not_called()
            for more in ({"translator": "ollama"}, {"llm_provider": "ollama", "llm_model": "m"}):
                self.assertTrue(llm_provider.wake({**cfg, "ollama_start": "1", **more}))
            opened.assert_called_with(self.base)

    def test_the_setting(self):
        db.init_db()
        self.command.return_value = []
        r = client().post("/api/settings", json={"ollama_start": "1"})
        self.assertEqual((r.status_code, "Ollama" in r.json()["detail"]), (400, True))
        self.command.return_value = ["ollama", "serve"]
        self.assertEqual(client().post("/api/settings", json={"ollama_start": "1"}).json()["ollama_start"], "1")
        self.assertEqual(client().post("/api/settings", json={"ollama_start": ""}).json()["ollama_start"], "")


if __name__ == "__main__":
    unittest.main()
