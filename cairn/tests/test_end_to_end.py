"""The whole program, run the way a person runs it.

The unit tests use fakes in the same process. This one starts `cairn` as a real
process, points it at a real socket that answers like a model, and then checks
the things a person would check: did the file appear, did the words arrive, did
it end by itself with a normal exit code.
"""

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import http.server

ROOT = pathlib.Path(__file__).resolve().parents[1]


class Model(http.server.BaseHTTPRequestHandler):
    """Answers like a small model that writes one file and says so."""

    calls = 0

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        type(self).calls += 1
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        if type(self).calls == 1:
            first = {"choices": [{"delta": {"tool_calls": [
                {"index": 0, "function": {"name": "write",
                                          "arguments": '{"path":"notes.txt",'}}]}}]}
            second = {"choices": [{"delta": {"tool_calls": [
                {"index": 0, "function": {"arguments": '"content":"made by the fake model"}'}}]}}]}
            pieces = [first, second]
        else:
            pieces = [{"choices": [{"delta": {"content": "Wrote "}}]},
                      {"choices": [{"delta": {"content": "notes.txt."}}]}]
        for piece in pieces:
            self.wfile.write(("data: " + json.dumps(piece) + "\n\n").encode())
            self.wfile.flush()
        self.wfile.write(b"data: [DONE]\n\n")

    def log_message(self, *args):
        pass


class TheWholeThing(unittest.TestCase):
    def test_it_writes_a_file_and_says_what_it_did(self):
        Model.calls = 0
        server = http.server.HTTPServer(("127.0.0.1", 0), Model)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        work = tempfile.mkdtemp(prefix="cairn-e2e-")
        self.addCleanup(shutil.rmtree, work, True)
        home = tempfile.mkdtemp(prefix="cairn-e2e-home-")
        self.addCleanup(shutil.rmtree, home, True)

        env = dict(os.environ)
        env.update({
            "PYTHONPATH": str(ROOT),
            "XDG_CONFIG_HOME": home,
            "CAIRN_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1",
            "CAIRN_MODEL": "fake-model",
            "CAIRN_API_KEY": "k",
        })
        finished = subprocess.run(
            [sys.executable, "-m", "cairn", "--once", "--yes", "write a file called notes.txt"],
            cwd=work, env=env, capture_output=True, text=True, timeout=120)

        self.assertEqual(finished.returncode, 0, finished.stdout + finished.stderr)
        made = pathlib.Path(work) / "notes.txt"
        self.assertTrue(made.is_file(), finished.stdout)
        self.assertEqual(made.read_text(encoding="utf-8"), "made by the fake model")
        self.assertIn("Wrote notes.txt.", finished.stdout.replace("\n", ""))
        self.assertIn("-- asking fake-model", finished.stdout)
        self.assertNotIn("Traceback", finished.stdout + finished.stderr)
        self.assertEqual(Model.calls, 2, "one call for the tool, one for the answer")

    def test_a_refusal_to_write_is_respected(self):
        Model.calls = 0
        server = http.server.HTTPServer(("127.0.0.1", 0), Model)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        work = tempfile.mkdtemp(prefix="cairn-e2e-no-")
        self.addCleanup(shutil.rmtree, work, True)
        home = tempfile.mkdtemp(prefix="cairn-e2e-home-")
        self.addCleanup(shutil.rmtree, home, True)
        env = dict(os.environ)
        env.update({
            "PYTHONPATH": str(ROOT),
            "XDG_CONFIG_HOME": home,
            "CAIRN_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1",
            "CAIRN_MODEL": "fake-model",
            "CAIRN_API_KEY": "k",
        })
        # No --yes, and the answer to the question is no.
        finished = subprocess.run(
            [sys.executable, "-m", "cairn", "--once", "write a file called notes.txt"],
            cwd=work, env=env, input="n\n", capture_output=True, text=True, timeout=120)
        self.assertFalse((pathlib.Path(work) / "notes.txt").exists(), finished.stdout)
        self.assertIn("refused the change", finished.stdout.lower() + finished.stderr.lower())
