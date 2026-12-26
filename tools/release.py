#!/usr/bin/env python3
"""Prepares a release and checks that its places agree. Works on files only: no push, no tag, no pull request. The steps of a
release: docs/releasing.md. How to write a file in changes/: changes/README.md.

usage:
  tools/release.py prepare [--candidate N] [--first-stable] [--repo OWNER/NAME]
                                      work out the next version from changes/ and write it in plugin.json, the listing, CHANGELOG.md
                                      and README.md. Exit 1, with nothing written, when there are no changes or the places disagree.
  tools/release.py check [--tag TAG]  exit 1 and one line per place whose version differs from the others. With TAG also when it differs,
                                      or when changes/ still holds a file: the release would leave that change out.
  tools/release.py changes [--repo OWNER/NAME] BASE HEAD
                                      the rule for a pull request, from the merge base of BASE and HEAD. Exit 1 when it changes the
                                      program and adds no file to changes/, removes the file of another change, or changes the version
                                      or the listing and is not exactly what `prepare` makes.
"""

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ".claude-plugin/plugin.json"
LISTING = ".claude-plugin/marketplace.json"
CHANGELOG = "CHANGELOG.md"
README = "README.md"
WRITTEN = (PLUGIN, LISTING, CHANGELOG, README)
REPO = "agent-factory-dev/agent-factory"
KINDS = ("breaking", "new", "fixed")  # in the order of the changelog
VERSION = r"\d+\.\d+\.\d+(?:-rc\.\d+)?"
STATED = re.compile(rf"(?<=This is v){VERSION}(?![\w+-]|\.\w)")  # how README.md states the version
CHANGE = re.compile(r"changes/(?!README\.md)[^/]+\.md")
# The one rule for which pull requests need a file in changes/: every path counts as the program, pages for users included, except
# these. They cannot affect a user: tests, CI and its tools, reports, and the pages about working on this repository.
INTERNAL = re.compile(
    r"(tests|tools|changes|\.github)/.*"
    r"|CLAUDE\.md|CHANGELOG\.md|RESULTS\.md|\.gitignore|pyproject\.toml"
    r"|docs/(ci|releasing)\.md|docs/research/.*"
    r"|(?!bot/).+/README\.md"  # what is in a folder; bot/README.md also tells a user how to set the bot up
)


class Refused(Exception):
    """Why a command stops, for the person who ran it."""


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def waiting():
    """The paths of the files in changes/, usable or not."""
    return [p for f in sorted((ROOT / "changes").glob("*")) if CHANGE.fullmatch(p := f"changes/{f.name}")]


def read_change(path):
    if (ROOT / path).is_symlink():
        raise OSError
    return read(path)


def parse(paths, get):
    """[(kind, [paragraph])] of these files of changes/, whose texts get(path) gives."""
    found, bad = [], []
    for path in paths:
        try:
            head, _, text = get(path).partition("\n")
            if "\ufffd" in text:  # git() puts it where the bytes are no UTF-8
                raise ValueError
        except (OSError, ValueError):
            bad.append(f"{path}: is not a plain file with UTF-8 text")
            continue
        kind = head.removeprefix("kind:").strip()
        items = [" ".join(p.split()) for p in re.split(r"\n\s*\n", text) if p.strip()]
        if not head.startswith("kind:") or kind not in KINDS:
            bad.append(f"{path}: the first line is not `kind: ` and one of {', '.join(KINDS)}")
        elif not items or re.search(r"^[ \t]*([-*+>]|#+|\d+[.)])\s", text, re.MULTILINE):
            bad.append(f"{path}: needs plain sentences after the first line, no list and no heading")
        found.append((kind, items))
    if bad:
        raise Refused("\n".join(bad))
    return found


def plugin_version(text):
    """The version in the text of a plugin.json, or None."""
    try:
        version = json.loads(text)["version"]
    except (ValueError, TypeError, KeyError):
        return None
    return version if isinstance(version, str) else None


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
    places = {PLUGIN: lambda: plugin_version(read(PLUGIN)), LISTING: listed, CHANGELOG: newest, README: stated}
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
    if tag is not None:
        bad += [f"{path}: this change is not in the release: prepare again" for path in waiting()]
    return bad


def following(version, kinds, first_stable=False):
    """The version after `version` for changes of these kinds."""
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise Refused(f"{version} is a candidate: prepare from the last release, on a branch without the candidate")
    if not kinds:
        raise Refused("no changes since the last release: changes/ holds no file")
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


def written(get, changes, candidate, first_stable, repo, day):
    """(the next version, {path: its new text}) from the texts get(path) gives. `changed` works a release out again with it."""
    manifest = json.loads(get(PLUGIN))
    old = manifest["version"]
    new = following(old, [kind for kind, _ in changes], first_stable) + (f"-rc.{candidate}" if candidate else "")
    section = f"## v{new} ({day.day} {day:%B %Y})\n\n"
    for kind in KINDS:
        if items := [i for k, texts in changes if k == kind for i in texts]:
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
    log = get(CHANGELOG)
    at = re.search(r"^## ", log, re.MULTILINE).start()
    return new, {
        PLUGIN: re.sub(rf'("version"\s*:\s*"){re.escape(old)}"', rf'\g<1>{new}"', get(PLUGIN), count=1),
        LISTING: json.dumps(listing, indent=2, ensure_ascii=False) + "\n",
        CHANGELOG: log[:at] + section + log[at:],
        README: STATED.sub(new, get(README)),
    }


def prepare(candidate, first_stable, repo):
    """Everything is worked out before the first file is written, so a refusal leaves the files as they were."""
    if bad := faults():
        raise Refused("\n".join(["the places disagree about the last release:", *bad]))
    paths = waiting()
    new, texts = written(read, parse(paths, read_change), candidate, first_stable, repo, date.today())
    for path, text in texts.items():
        (ROOT / path).write_text(text, encoding="utf-8")
    for path in paths:
        (ROOT / path).unlink()
    print(f"prepared v{new}, changes used: {len(paths)}")


def git(*args):
    r = subprocess.run(["git", "-C", str(ROOT), *args], check=False, capture_output=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise Refused(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


def at(commit):
    return lambda path: git("show", f"{commit}:{path}")


def held(commit):
    """The paths of the files in changes/ at this commit."""
    return [p for p in git("ls-tree", "-z", "--name-only", commit, "changes/").split("\0") if CHANGE.fullmatch(p)]


def usable(commit, path):
    try:
        return bool(parse([path], at(commit)))
    except Refused:
        return False


def changed(base, head, repo):
    """Refuses a pull request that breaks the rule of changes/."""
    parse(waiting(), read_change)
    start = git("merge-base", base, head).strip()
    # --no-renames: a moved file shows its old path too
    lines = git("diff", "--no-renames", "--name-status", "-z", start, head, "--").split("\0")
    paths = dict(zip(lines[1::2], lines[::2], strict=False))
    program = [p for p in paths if not INTERNAL.fullmatch(p)]
    if PLUGIN in paths and plugin_version(git("show", f"{start}:{PLUGIN}")) != plugin_version(git("show", f"{head}:{PLUGIN}")):
        return released(start, head, program, repo)
    gone = [p for p, how in paths.items() if CHANGE.fullmatch(p) and how not in "AM"]
    bad = [f"{p}: belongs to another change; only a release removes it" for p in gone if usable(start, p)]
    if LISTING in paths:
        bad.append(f"{LISTING}: only `prepare` writes it, for a release")
    merged = held(base)  # a file of the pull request that this one was built on does not count
    if program and not any(how == "A" and CHANGE.fullmatch(p) and p not in merged for p, how in paths.items()):
        bad += ["this changes the program and adds no file to changes/ (changes/README.md says how):", *program]
    if bad:
        raise Refused("\n".join(bad))


def released(start, head, program, repo):
    """Refuses a change of the version unless it is what `prepare` makes at `start`: worked out again and compared, file by file."""

    def now(path):
        try:
            return at(head)(path)
        except Refused:  # not there
            return None

    version = plugin_version(now(PLUGIN)) or ""
    candidate = re.search(r"-rc\.([1-9]\d*)$", version)
    first_stable = version.startswith("1.0.0") and (plugin_version(at(start)(PLUGIN)) or "").startswith("0.")
    try:  # the day is the only thing that cannot be worked out: any real one will do
        day = datetime.strptime(re.search(r"^## v\S+ \((.*)\)$", now(CHANGELOG), re.MULTILINE)[1], "%d %B %Y").date()
    except (ValueError, TypeError):
        day = date.today()
    new, texts = written(at(start), parse(held(start), at(start)), candidate and candidate[1], first_stable, repo, day)
    bad = [f"v{new} is a candidate: it is for a rehearsal in another repository"] if candidate and repo == REPO else []
    bad += [f"{path}: is not what `prepare` writes for v{new}" for path, text in texts.items() if now(path) != text]
    # changes/ as it is here counts too: GitHub checks a pull request merged with main, where a new change may wait
    bad += [f"{path}: this change is not in the release: prepare again" for path in sorted({*held(head), *waiting()})]
    bad += [f"{path}: a release changes nothing else of the program" for path in program if path not in WRITTEN]
    if bad:
        raise Refused("\n".join(["this changes the version and is not what `prepare` makes:", *bad]))


def matching(pattern, what):
    def parse(text):
        if not re.fullmatch(pattern, text):
            raise argparse.ArgumentTypeError(f"{text!r} is not {what}")
        return text

    return parse


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    repo = matching(r"[\w.-]+/[\w.-]+", "OWNER/NAME")
    p = commands.add_parser("prepare", help="write the next version in every place")
    p.add_argument("--candidate", metavar="N", type=matching(r"[1-9]\d*", "a whole number from 1"), help="<version>-rc.N, for a rehearsal")
    p.add_argument("--first-stable", action="store_true", help="go to 1.0.0, which is never worked out")
    p.add_argument("--repo", metavar="OWNER/NAME", type=repo, default=REPO, help="for the listing")
    p = commands.add_parser("check", help="do the places agree?")
    p.add_argument("--tag", help="must name the same version, with no change left over")
    p = commands.add_parser("changes", help="does this change need a file in changes/?")
    p.add_argument("--repo", metavar="OWNER/NAME", type=repo, default=REPO, help="the one a release must list")
    p.add_argument("base")
    p.add_argument("head")
    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            prepare(args.candidate, args.first_stable, args.repo)
        elif args.command == "changes":
            changed(args.base, args.head, args.repo)
        elif bad := faults(args.tag):
            raise Refused("\n".join(bad))
    except Refused as e:
        print(e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
