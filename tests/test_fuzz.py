"""The fuzz harnesses, built and run over junk once, on every test run.

`compositor/fuzz` holds libFuzzer entry points for the three pieces of code that
read text written by someone else: the config parser, the JSON writer and the
buffer builder. Running them for an hour is a thing a person does (see
CONTRIBUTING.md); running them for a second over a fixed pile of junk is a thing
CI can do, and it is the difference between a harness that works and a harness
that quietly stopped compiling a year ago.

The junk is generated here, so the same input is tried every time and a failure
is reproducible. The compiler and the sanitizers are the only things needed: no
wlroots, no GTK, no screen.
"""

import os
import pathlib
import random
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
FUZZ = ROOT / "compositor" / "fuzz"
SRC = ROOT / "compositor" / "src"

# One main for all three: libFuzzer calls the function below, and so does this.
DRIVER = """#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>

int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size);

int main(int argc, char **argv) {
    for (int i = 1; i < argc; i++) {
        FILE *f = fopen(argv[i], "rb");
        if (f == NULL) continue;
        if (fseek(f, 0, SEEK_END) != 0) { fclose(f); continue; }
        long n = ftell(f);
        if (n < 0) { fclose(f); continue; }
        rewind(f);
        uint8_t *buf = malloc((size_t)n + 1);
        if (buf == NULL) { fclose(f); continue; }
        if (fread(buf, 1, (size_t)n, f) == (size_t)n) {
            LLVMFuzzerTestOneInput(buf, (size_t)n);
        }
        free(buf);
        fclose(f);
    }
    return 0;
}
"""

# The extra source each harness is linked with: the code it fuzzes.
EXTRA = {
    "config": ["config_file.c"],
    "json": ["json.c"],
    "buf": [],
    "ipc": ["ipc_line.c"],
}

# Junk that looks like the real thing in the places that matter: long lines,
# numbers with letters after them, unclosed quotes, non-UTF-8 bytes.
ALPHABET = b"abcdefghijklmnopqrstuvwxyz =\n\t#\"'0123456789.:-_,;\\*()[]HC\x00\xff"


def compiler():
    for name in (os.environ.get("CC"), "cc", "gcc", "clang"):
        if name and shutil.which(name):
            return name
    return None


class Harnesses(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cc = compiler()
        if cls.cc is None:
            raise unittest.SkipTest("no C compiler on this machine")
        cls.base = tempfile.mkdtemp(prefix="tessera-fuzz-tests-")
        cls.addClassCleanup(shutil.rmtree, cls.base, True)
        cls.driver = pathlib.Path(cls.base, "driver.c")
        cls.driver.write_text(DRIVER, encoding="utf-8")

        # Junk of our own, made the same way every run.
        cls.junk = []
        rng = random.Random(20261128)
        for number in range(12):
            data = bytes(rng.choice(ALPHABET) for _ in range(rng.randrange(0, 3000)))
            path = pathlib.Path(cls.base, f"junk{number}")
            path.write_bytes(data)
            cls.junk.append(path)
        long_line = pathlib.Path(cls.base, "longline")
        long_line.write_bytes(b"wallpaper=" + b"A" * 5000 + b"\n")
        cls.junk.append(long_line)
        # And the real settings files, which must not be able to crash it either.
        for sample in (ROOT / "tests" / "config-sample",
                       ROOT / "compositor" / "tests" / "config-limits-sample"):
            if sample.exists():
                cls.junk.append(sample)

    def build(self, name):
        binary = pathlib.Path(self.base, name)
        command = [self.cc, "-std=c11", "-O1", "-g", "-I", str(SRC),
                   "-fsanitize=address,undefined", "-o", str(binary),
                   str(self.driver), str(FUZZ / f"fuzz_{name}.c")]
        command += [str(SRC / extra) for extra in EXTRA[name]]
        command.append("-lm")
        done = subprocess.run(command, capture_output=True, text=True)
        if done.returncode != 0 and "sanitize" in done.stderr:
            # A compiler without the sanitiser runtimes still has something to
            # say about C; a harness that does not compile is not worth running.
            raise unittest.SkipTest(f"{self.cc} has no sanitizer runtimes")
        self.assertEqual(done.returncode, 0, f"fuzz_{name}.c no longer compiles:\n{done.stderr}")
        return binary

    def run_one(self, name):
        binary = self.build(name)
        done = subprocess.run([str(binary)] + [str(path) for path in self.junk],
                              capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0,
                         f"fuzz_{name} crashed on the junk in this test:\n"
                         f"{done.stdout}\n{done.stderr}")
        for sign in ("ERROR: AddressSanitizer", "runtime error:", "SEGV"):
            self.assertNotIn(sign, done.stderr, f"fuzz_{name}: {done.stderr}")

    def test_the_config_parser_survives_junk(self):
        self.run_one("config")

    def test_the_json_writer_survives_junk(self):
        self.run_one("json")

    def test_the_buffer_builder_survives_junk(self):
        self.run_one("buf")

    def test_the_socket_line_splitter_survives_junk(self):
        self.run_one("ipc")


if __name__ == "__main__":
    unittest.main()
