#!/usr/bin/env python3
"""Prepares a release and checks that its places agree. Works on files only: no push, no tag, no pull request. The steps of a
release: docs/releasing.md. How to write a file in changes/: changes/README.md.

usage:
  tools/release.py prepare [--candidate N] [--first-stable] [--repo OWNER/NAME]
                                      work out the next version from changes/ and write it in plugin.json, the listing, CHANGELOG.md
                                      and README.md. Exit 1, with nothing written, when there are no changes or the places disagree.
  tools/release.py check [--tag TAG]  exit 1 and one line per place whose version differs from the others, or when TAG does.
  tools/release.py changes BASE HEAD  exit 1 when a file of the program changed since the merge base of BASE and HEAD and no file was
                                      added to changes/, or when a file there cannot be used.
"""

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ".claude-plugin/plugin.json"
LISTING = ".claude-plugin/marketplace.json"
CHANGELOG = "CHANGELOG.md"
README = "README.md"
REPO = "agent-factory-dev/agent-factory"
KINDS = ("breaking", "new", "fixed")  # in the order of the changelog
VERSION = r"\d+\.\d+\.\d+(?:-rc\.\d+)?"
STATED = re.compile(rf"(?<=This is v){VERSION}")  # how README.md states the version
CHANGE = re.compile(r"changes/(?!README\.md)[^/]+\.md")
# The one rule for which pull requests need a file in changes/: every path counts as the program, pages for users included, except
# these. They cannot affect a user: tests, CI and its tools, and the pages about working on this repository.
INTERNAL = re.compile(
    r"(tests|tools|changes|\.github)/.*"
    r"|CLAUDE\.md|CHANGELOG\.md|\.gitignore|pyproject\.toml"
    r"|docs/(ci|releasing)\.md"
    r"|(?!bot/).+/README\.md"  # what is in a folder; bot/README.md also tells a user how to set the bot up
)


class Refused(Exception):
    """Why a command stops, for the person who ran it."""


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def pending():
    """[(path, kind, [paragraph])] of the files in changes/."""
    found, bad = [], []
    for f in sorted((ROOT / "changes").glob("*.md")):
        path = f"changes/{f.name}"
        if not CHANGE.fullmatch(path):
            continue
        head, _, text = f.read_text(encoding="utf-8").partition("\n")
        kind = head.removeprefix("kind:").strip()
        items = [" ".join(p.split()) for p in re.split(r"\n\s*\n", text) if p.strip()]
        if not head.startswith("kind:") or kind not in KINDS:
            bad.append(f"{path}: the first line is not `kind: ` and one of {', '.join(KINDS)}")
        elif not items or any(re.match(r"([-*+>]|#+|\d+[.)])\s", i) for i in items):
            bad.append(f"{path}: needs plain sentences after the first line, no list and no heading")
        found.append((path, kind, items))
    if bad:
        raise Refused("\n".join(bad))
    return found


def listed():
    """The version the listing's tag names, or the tag itself when it is not `v` and a version."""
    (entry,) = json.loads(read(LISTING))["plugins"]
    ref = entry["source"]["ref"]
    return ref[1:] if re.fullmatch(f"v{VERSION}", ref) else ref


def newest():
    """The version of the changelog's first section."""
    return re.match(rf"v({VERSION})(?: |$)", re.search(r"^## (.*)$", read(CHANGELOG), re.MULTILINE)[1])[1]


def stated():
    (version,) = STATED.findall(read(README))
    return version


def versions():
    """{place: its version, or None when none can be read}. A repository with no listing yet has no such place."""
    found = {}
    places = {PLUGIN: lambda: json.loads(read(PLUGIN))["version"], LISTING: listed, CHANGELOG: newest, README: stated}
    for path, get in places.items():
        if path == LISTING and not (ROOT / LISTING).exists():
            continue
        try:
            found[path] = get()
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            found[path] = None
    return found


def faults(tag=None):
    """One line per place that differs from the version most places have (plugin.json's when it is a draw)."""
    found = versions()
    known = Counter(v for v in found.values() if v)
    release = known.most_common(1)[0][0] if known else None
    bad = [
        f"{path}: {f'has version {v}, the release is {release}' if v else 'no version can be read'}"
        for path, v in found.items()
        if not v or v != release
    ]
    if tag is not None and tag != f"v{release}":
        bad.append(f"tag {tag}: the release is v{release}")
    return bad


def following(version, kinds, first_stable=False):
    """The version after `version` for changes of these kinds."""
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise Refused(f"{version} is a candidate: prepare from the last release, on a branch without the candidate")
    major, middle, last = map(int, version.split("."))
    if first_stable:
        if major:
            raise Refused(f"--first-stable is the step to 1.0.0, and the version is {version} already")
        return "1.0.0"
    if major and "breaking" in kinds:
        return f"{major + 1}.0.0"
    if {"breaking", "new"} & set(kinds):
        return f"{major}.{middle + 1}.0"
    return f"{major}.{middle}.{last + 1}"


def prepare(candidate, first_stable, repo):
    """Everything is worked out before the first file is written, so a refusal leaves the files as they were."""
    if bad := faults():
        raise Refused("\n".join(["the places disagree about the last release:", *bad]))
    changes = pending()
    if not changes:
        raise Refused("no changes since the last release: changes/ holds no file")
    manifest = json.loads(read(PLUGIN))
    old = manifest["version"]
    new = following(old, [kind for _, kind, _ in changes], first_stable)
    if candidate:
        new += f"-rc.{candidate}"
    today = date.today()
    section = f"## v{new} ({today.day} {today:%B %Y})\n\n"
    for kind in KINDS:
        if items := [i for _, k, texts in changes if k == kind for i in texts]:
            section += f"### {kind.capitalize()}\n\n" + "".join(f"- {i}\n" for i in items) + "\n"
    listing = {
        "name": repo.split("/")[0],
        "description": manifest["description"],
        "owner": {"name": repo.split("/")[0]},
        "plugins": [
            {
                "name": manifest["name"],
                "description": manifest["description"],
                "source": {"source": "github", "repo": repo, "ref": f"v{new}"},
            }
        ],
    }
    log = read(CHANGELOG)
    at = re.search(r"^## ", log, re.MULTILINE).start()
    texts = {
        PLUGIN: re.sub(rf'("version"\s*:\s*"){re.escape(old)}"', rf'\g<1>{new}"', read(PLUGIN), count=1),
        LISTING: json.dumps(listing, indent=2, ensure_ascii=False) + "\n",
        CHANGELOG: log[:at] + section + log[at:],
        README: STATED.sub(new, read(README)),
    }
    for path, text in texts.items():
        (ROOT / path).write_text(text, encoding="utf-8")
    for path, _, _ in changes:
        (ROOT / path).unlink()
    print(f"prepared v{new} from v{old}, changes used: {len(changes)}")


def git(*args):
    r = subprocess.run(["git", "-C", str(ROOT), *args], check=False, capture_output=True, text=True)
    if r.returncode:
        raise Refused(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


def changed(base, head):
    """Refuses a pull request that changes the program and says nothing about it in changes/."""
    pending()
    start = git("merge-base", base, head).strip()
    # --no-renames: a moved file shows its old path too
    lines = git("diff", "--no-renames", "--name-status", "-z", start, head, "--").split("\0")
    paths = dict(zip(lines[1::2], lines[::2], strict=False))
    program = [p for p in paths if not INTERNAL.fullmatch(p)]
    if PLUGIN in program:
        before, after = (re.sub(VERSION, "", git("show", f"{commit}:{PLUGIN}"), count=1) for commit in (start, head))
        if before == after:  # only its version changed: a release, whose own files need nothing in changes/
            program = [p for p in program if p not in (PLUGIN, LISTING, README)]
    if program and not any(how == "A" and CHANGE.fullmatch(p) for p, how in paths.items()):
        raise Refused("\n".join(["this changes the program and adds no file to changes/ (changes/README.md says how):", *program]))


def matching(pattern, what):
    def parse(text):
        if not re.fullmatch(pattern, text):
            raise argparse.ArgumentTypeError(f"{text!r} is not {what}")
        return text

    return parse


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("prepare", help="write the next version in every place")
    p.add_argument("--candidate", metavar="N", type=matching(r"[1-9]\d*", "a whole number from 1"), help="<version>-rc.N, for a rehearsal")
    p.add_argument("--first-stable", action="store_true", help="go to 1.0.0, which is never worked out")
    p.add_argument("--repo", metavar="OWNER/NAME", type=matching(r"[\w.-]+/[\w.-]+", "OWNER/NAME"), default=REPO, help="for the listing")
    p = commands.add_parser("check", help="do the places agree?")
    p.add_argument("--tag", help="must name the same version")
    p = commands.add_parser("changes", help="does this change need a file in changes/?")
    p.add_argument("base")
    p.add_argument("head")
    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            prepare(args.candidate, args.first_stable, args.repo)
        elif args.command == "changes":
            changed(args.base, args.head)
        elif bad := faults(args.tag):
            raise Refused("\n".join(bad))
    except Refused as e:
        print(e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
