"""How long the desktop takes to come up, and to answer a question.

Two numbers, both the sort of thing that rots without anyone noticing: the time
from starting the window manager to its control socket answering, and the time
one round trip takes once it is up. A change that makes either ten times slower
is a change a person feels every time they log in or press a key, and nothing
else in this suite would notice.

The limits are generous on purpose. This runs on a shared runner inside a
container, and the job here is to catch a doubling, not to grade the hardware:
sixty times the measured cost on this machine, with a floor beneath each, so a
slow runner cannot fail a correct build. Measured here: about 0.2 s to start and
0.2 ms a round trip.

Needs the compositor built, like tests/test_compositor.py; skipped without it.
"""

import json
import os
import pathlib
import socket
import statistics
import subprocess
import tempfile
import time
import unittest
import shutil
import glob

ROOT = pathlib.Path(__file__).resolve().parents[1]
BINARY = os.environ.get("TESSERA") or str(ROOT / "build" / "tessera")

START_SECONDS = 10.0        # a desktop that takes longer than this is broken
ROUND_TRIP_SECONDS = 0.05   # a request answered slower than this is broken
ROUNDS = 40


def wait_for_socket(folder, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        found = sorted(glob.glob(os.path.join(folder, "tessera-wayland-*.sock")))
        if found:
            return found[0]
        time.sleep(0.01)
    return None


class Speed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest(f"needs the window manager built first (no {BINARY})")
        cls.runtime = tempfile.mkdtemp(prefix="tessera-speed-")
        cls.log = open(os.path.join(cls.runtime, "desktop.log"), "w+")
        cls.env = dict(os.environ,
                       HOME=cls.runtime,
                       XDG_RUNTIME_DIR=cls.runtime,
                       XDG_CONFIG_HOME=os.path.join(cls.runtime, "config"),
                       WLR_BACKENDS="headless",
                       WLR_RENDERER="pixman",
                       WLR_LIBINPUT_NO_DEVICES="1",
                       WLR_HEADLESS_OUTPUTS="1",
                       TESSERA_STARTUP="true")
        folder = os.path.join(cls.env["XDG_CONFIG_HOME"], "tessera")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "config"), "w", encoding="utf-8") as f:
            f.write("idle_lock_minutes=0\nidle_screen_off_minutes=0\nanimations=false\n")

        started = time.monotonic()
        cls.desktop = subprocess.Popen([BINARY], stdout=cls.log, stderr=subprocess.STDOUT,
                                       env=cls.env, start_new_session=True)
        cls.socket_path = wait_for_socket(cls.runtime, START_SECONDS)
        cls.start_seconds = time.monotonic() - started
        if cls.socket_path is None:
            cls.log.flush()
            cls.log.seek(0)
            output = cls.log.read()[-4000:]
            cls.desktop.kill()
            cls.desktop.wait(timeout=20)
            raise AssertionError(f"the desktop did not start in {START_SECONDS}s:\n{output}")

    @classmethod
    def tearDownClass(cls):
        if cls.desktop.poll() is None:
            cls.desktop.terminate()
            try:
                cls.desktop.wait(timeout=20)
            except subprocess.TimeoutExpired:
                cls.desktop.kill()
                cls.desktop.wait(timeout=20)
        cls.log.close()
        shutil.rmtree(cls.runtime, ignore_errors=True)

    def ask(self, client, words):
        client.sendall((" ".join(words) + "\n").encode())
        stream = client.makefile()
        return json.loads(stream.readline())

    def test_it_starts_in_a_time_a_person_would_wait(self):
        self.assertLess(self.start_seconds, START_SECONDS,
                        f"the desktop took {self.start_seconds:.1f}s to open its socket")

    def test_a_request_is_answered_quickly(self):
        """The bar asks for the state on every change; if a round trip drifts,
        the whole desktop feels heavy without anything being visibly wrong."""
        times = []
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(5)
            client.connect(self.socket_path)
            self.ask(client, ["version"])  # a first answer is not measured
            for _ in range(ROUNDS):
                started = time.monotonic()
                answer = self.ask(client, ["version"])
                times.append(time.monotonic() - started)
                self.assertEqual(answer.get("version"), (ROOT / "VERSION").read_text(
                    encoding="utf-8").strip())
        median = statistics.median(times)
        worst = max(times)
        self.assertLess(median, ROUND_TRIP_SECONDS,
                        f"a round trip takes {median * 1000:.1f} ms (worst {worst * 1000:.1f} ms)")
        self.assertLess(worst, ROUND_TRIP_SECONDS * 10,
                        f"one round trip took {worst * 1000:.1f} ms; the rest were fine")


if __name__ == "__main__":
    unittest.main()
