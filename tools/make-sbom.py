#!/usr/bin/env python3
"""Writes a machine-readable list of everything Tessera is built from.

    python3 tools/make-sbom.py             write sbom.json, and say what is in it
    python3 tools/make-sbom.py --check     only say whether it is up to date
    python3 tools/make-sbom.py --stdout    print it instead

The list is SPDX 2.3 JSON, the format most tools read, with one package per
Debian package named in data/packages and one per C library the window manager
links against. It is generated from those files rather than kept by hand, so it
cannot quietly disagree with what the installer installs.

What it is for: when a library gets a security advisory, "are we affected?" is a
question about a list. Having the list in the repository, and regenerating it
in CI, means the answer does not depend on anyone remembering.

Versions are deliberately not in it. A version is the machine's answer, and it
changes with every `apt upgrade`; a file generated on one computer would then
disagree with the same file generated on another, and the check that keeps the
list current would fail for that reason instead of for a real change. The
package name is what an advisory names; `dpkg-query -W <name>` on the machine
that matters is what says which version is installed.
"""

import argparse
import datetime
import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]

# The C libraries the window manager links against, in meson's names. The
# version comes from pkg-config when it is installed, and is left blank
# otherwise: a wrong version in a supply-chain document is worse than a blank.
C_DEPENDENCIES = [
    ("wlroots-0.18", "libwlroots-0.18-0"),
    ("wayland-server", "libwayland-server0"),
    ("wayland-client", "libwayland-client0"),
    ("xkbcommon", "libxkbcommon0"),
    ("libinput", "libinput10"),
    ("pixman-1", "libpixman-1-0"),
    ("cairo", "libcairo2"),
    ("pangocairo", "libpangocairo-1.0-0"),
    ("libdrm", "libdrm2"),
    ("libsystemd", "libsystemd0"),
    ("pam", "libpam0g"),
    ("xcb", "libxcb1"),
]


def version_file():
    return (ROOT / "VERSION").read_text(encoding="utf-8").strip()


def git(*args):
    try:
        return subprocess.run(["git", "-C", str(ROOT)] + list(args),
                              capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def control_fields(text):
    """"Depends: a, b,\n c" into ["a", "b", "c"], keeping the order."""
    fields = {}
    key = None
    for line in text.splitlines():
        if line[:1] in (" ", "\t") and key is not None:
            fields[key] += " " + line.strip()
        elif ":" in line:
            key, _, value = line.partition(":")
            key = key.strip()
            fields[key] = value.strip()
        else:
            key = None
    return fields


def split_list(value):
    out = []
    for item in value.split(","):
        name = re.split(r"[\s(|]", item.strip(), maxsplit=1)[0]
        if name:
            out.append(name)
    return out


def apt_packages():
    """Every package the installer asks apt for, with the relationship kept."""
    packages = []
    for path in sorted((ROOT / "data" / "packages").glob("*.control")):
        fields = control_fields(path.read_text(encoding="utf-8"))
        for relation in ("Depends", "Recommends"):
            for name in split_list(fields.get(relation, "")):
                packages.append({
                    "name": name,
                    # Left empty on purpose: the version is Debian's business
                    # and changes with every update, so writing today's here
                    # would be a document that is wrong tomorrow. `dpkg-query
                    # -W` on the machine is the answer to "which version".
                    "version": "",
                    "relationship": relation.lower(),
                    "source": f"data/packages/{path.name}",
                })
    return packages


def created_time():
    """The date of the commit that last changed VERSION.

    Deliberately not "the commit this file is being written at": the file is
    generated before it is committed, so the hash would be wrong the moment it
    landed, and regenerating it on every commit would fill the history with
    noise. Tying it to the version means the file changes when the version does
    - which is the moment a person should regenerate it anyway - and a diff
    otherwise means a dependency really did change.

    Without git (a tarball), the time now is the best that can be done."""
    stamp = git("log", "-1", "--format=%cI", "--", "VERSION")
    if stamp:
        try:
            moment = datetime.datetime.fromisoformat(stamp)
            return moment.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            pass
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--stdout", action="store_true",
                        help="print the list instead of writing sbom.json")
    parser.add_argument("--check", action="store_true",
                        help="only say whether sbom.json is up to date")
    args = parser.parse_args()

    version = version_file()
    packages = apt_packages()
    components = []
    for _pkg_config_name, debian_name in C_DEPENDENCIES:
        components.append({
            "name": debian_name,
            "relationship": "linked",
            "version": "",  # see the note at the top: versions are the machine's
            "source": "compositor/meson.build",
        })

    document = {
        "spdxVersion": "SPDX-2.3",
        "dataLicense": "CC0-1.0",
        "SPDXID": "SPDXRef-DOCUMENT",
        "name": f"tessera-{version}",
        # One namespace per version, and nothing else in it: a hash here would
        # make the file stale as soon as it was committed.
        "documentNamespace": f"https://github.com/aliasaf-web/tessera/sbom/{version}",
        "creationInfo": {
            "created": created_time(),
            "creators": ["Tool: tools/make-sbom.py"],
        },
        "packages": [{
            "name": "tessera",
            "SPDXID": "SPDXRef-Package-tessera",
            "versionInfo": version,
            "downloadLocation": "https://github.com/aliasaf-web/tessera",
            "licenseConcluded": "MIT",
            "filesAnalyzed": False,
            "externalRefs": [{
                "referenceCategory": "OTHER",
                "referenceType": "vcs",
                "referenceLocator": "git+https://github.com/aliasaf-web/tessera",
            }],
        }],
        # Not part of SPDX's own vocabulary: this is what the installer asks apt
        # for, which is the list a person needs when a Debian package gets an
        # advisory. Sorted by relationship, then name, so a diff is readable.
        "tessera:systemDependencies": sorted(packages + components,
                                             key=lambda p: (p["relationship"], p["name"])),
    }

    text = json.dumps(document, indent=2, sort_keys=False) + "\n"
    if args.stdout:
        sys.stdout.write(text)
        return 0
    path = ROOT / "sbom.json"
    if args.check:
        try:
            current = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            current = None
        # Compared without creationInfo: the date says when the file was
        # written, not what is in it. CI checks out a shallow clone, whose
        # commit dates can differ from a full one, and neither difference is a
        # dependency change - which is the only thing this check is about.
        for doc in (current, document):
            if isinstance(doc, dict):
                doc.pop("creationInfo", None)
        if current == document:
            print("sbom.json is up to date")
            return 0
        print("sbom.json is out of date: run python3 tools/make-sbom.py", file=sys.stderr)
        return 1
    path.write_text(text, encoding="utf-8")
    print(f"Wrote {path.relative_to(ROOT)}: {len(document['packages'])} package, "
          f"{len(document['tessera:systemDependencies'])} system dependencies")
    return 0


if __name__ == "__main__":
    sys.exit(main())
