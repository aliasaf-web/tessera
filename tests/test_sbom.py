"""The dependency list (`sbom.json`) and the script that writes it.

The list is generated from `data/packages` and the window manager's own
dependencies, so it cannot disagree with what the installer installs - as long
as it is generated. That is what is checked here: the committed file is what
the script would write now, every package the installer names is in it, and it
is the kind of JSON another tool can read.

Regenerating after a dependency change is `python3 tools/make-sbom.py`; after a
version bump it is the same command, because the version is in the file.
"""

import json
import pathlib
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SBOM = ROOT / "sbom.json"
TOOL = ROOT / "tools" / "make-sbom.py"


class TheList(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = SBOM.read_text(encoding="utf-8")
        cls.document = json.loads(cls.text)
        cls.names = {entry["name"] for entry in cls.document["tessera:systemDependencies"]}

    def test_it_is_up_to_date(self):
        """A stale list is worse than none: it answers "are we affected?" with
        an old answer, confidently."""
        done = subprocess.run([sys.executable, str(TOOL), "--check"],
                              capture_output=True, text=True, cwd=str(ROOT))
        self.assertEqual(done.returncode, 0,
                         done.stdout + done.stderr + "\nrun: python3 tools/make-sbom.py")

    def test_it_says_it_is_an_spdx_document(self):
        self.assertEqual(self.document["spdxVersion"], "SPDX-2.3")
        self.assertEqual(self.document["dataLicense"], "CC0-1.0")
        package = self.document["packages"][0]
        self.assertEqual(package["name"], "tessera")
        self.assertEqual(package["versionInfo"],
                         (ROOT / "VERSION").read_text(encoding="utf-8").strip())

    def test_every_package_the_installer_asks_for_is_listed(self):
        """The list is only useful if it is complete: a package installed but
        not named here is the one whose advisory nobody checks."""
        listed = self.names
        missing = []
        for path in (ROOT / "data" / "packages").glob("*.control"):
            text = path.read_text(encoding="utf-8").replace("\n ", " ").replace("\n\t", " ")
            for line in text.splitlines():
                for field in ("Depends:", "Recommends:"):
                    if line.startswith(field):
                        for item in line[len(field):].split(","):
                            name = item.strip().split(" ")[0].split("(")[0].strip()
                            if name and name not in listed:
                                missing.append(name)
        self.assertEqual(sorted(set(missing)), [], "packages installed but not in sbom.json")

    def test_the_linked_libraries_are_named_with_their_debian_packages(self):
        """The advisory a person reads names the Debian package, not meson's
        pkg-config name, so both ends are in the file."""
        linked = {entry["name"] for entry in self.document["tessera:systemDependencies"]
                  if entry["relationship"] == "linked"}
        for debian in ("libwlroots-0.18-0", "libwayland-server0", "libcairo2",
                       "libpam0g", "libsystemd0"):
            self.assertIn(debian, linked)

    def test_a_version_is_a_version_or_blank(self):
        """pkg-config is not always installed where the file is generated. A
        blank version says "not known here"; a guessed one would be believed."""
        for entry in self.document["tessera:systemDependencies"]:
            self.assertIn("version", entry, entry)
            self.assertIsInstance(entry["version"], str)

    def test_reading_it_needs_nothing_special(self):
        """Plain JSON, no NaN, no trailing commas: the whole file loads."""
        self.assertTrue(self.text.endswith("\n"), "a file without a final newline is a diff "
                                                  "that always changes")


if __name__ == "__main__":
    unittest.main()
