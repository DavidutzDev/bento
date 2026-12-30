#!/usr/bin/env python3
"""Bento's registry, Mochi's list of plugins, themes and bentos.

    python3 bento.py add https://github.com/you/mochi-clock --tags time,widget
    python3 bento.py check clock
    python3 bento.py index

`add` writes packages/<id>.toml for a repository's newest commit, or moves a
package that is listed already to it. `check` reads packages the way the index
will. `index` writes the index.json Mochi downloads: GitHub Actions runs it on
every merge.

A package file says where the code is and which commit of it people get. The
rest, like the name, the version and the icon, is read from the manifest in
the repository at that commit. Nothing from a package's repository runs here,
and its files are never written out.

It needs Python 3.11 and git.
"""

import argparse
import json
import os
import posixpath
import re
import subprocess
import sys
import tempfile
import tomllib
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PACKAGES = ROOT / "packages"

# The manifest that tells what a repository holds, in the order Mochi looks.
MANIFESTS = {"bento": "mochi-bento.toml", "theme": "mochi-theme.toml", "plugin": "mochi-plugin.toml"}
# The oldest Mochi a plugin works with, when its package file says nothing:
# the first one that draws `.json` views.
MOCHI = "0.5.0"

ID = re.compile(r"[a-z][a-z0-9_-]*")
COMMIT = re.compile(r"[0-9a-f]{40}")
VERSION = re.compile(r"\d+(\.\d+){0,2}([-+].*)?")
REPOSITORY = re.compile(r"https://[\w.-]+(:\d+)?(/[\w.~+-]+)+")
PICTURE = re.compile(r"\.(png|jpe?g|webp)$", re.I)
FIELDS = {"repository", "commit", "tags", "mochi", "license", "screenshots", "maintainers", "withdrawn"}
# What `mochi bento publish` of Mochi 0.5.0 writes besides those.
OLD_FIELDS = {"kind", "name", "description", "homepage", "release"}


class Problem(Exception):
    """What is wrong with a package, for the person who added it."""


# Reading what people wrote.


def text(table, key, default=None):
    """A string, or `default`. One line, since it is shown on one."""
    value = table.get(key, default)
    if value is None:
        raise Problem(f"`{key}` is missing")
    if not isinstance(value, str):
        raise Problem(f"`{key}` must be text in quotes")
    return " ".join(value.split())


def texts(table, key):
    value = table.get(key, [])
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise Problem(f'`{key}` must be a list of texts, like ["one", "two"]')
    return value


def section(table, key):
    value = table.get(key, {})
    if not isinstance(value, dict):
        raise Problem(f"[{key}] must be a table")
    return value


def rows(table, key):
    value = table.get(key, [])
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise Problem(f"[[{key}]] must be tables")
    return value


def version(table, key="version", default=None):
    value = text(table, key, default)
    if not VERSION.fullmatch(value):
        raise Problem(f'`{key}` is {value!r}, not a version like "1.0.0"')
    return value


def newest(value):
    """What versions sort by."""
    numbers = [int(part) for part in re.split(r"[-+]", value)[0].split(".")]
    return numbers + [0] * (3 - len(numbers))


def load(path):
    """packages/<id>.toml, with what the older format says put in the new one."""
    try:
        table = tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise Problem(f"it isn't TOML: {error}") from None
    if not ID.fullmatch(path.stem) or path.stem == "mochi":
        raise Problem("the file is named after the package's id: lowercase letters, digits, - and _")
    if "release" in table:
        unknown = set(table) - FIELDS - OLD_FIELDS
        releases = rows(table, "release")
        fine = [each for each in releases if "yanked" not in each and "malicious" not in each]
        current = max(fine or releases, key=lambda each: newest(version(each)), default=None)
        if current is None:
            raise Problem("it has no [[release]]")
        table["commit"] = current.get("commit")
        table["mochi"] = current.get("mochi", MOCHI)
        table["withdrawn"] = [
            {
                "version": each.get("version"),
                "commit": each.get("commit"),
                "reason": each.get("malicious", each.get("yanked")),
                "harmful": "malicious" in each,
            }
            for each in releases
            if each not in fine
        ]
    else:
        unknown = set(table) - FIELDS
    if unknown:
        raise Problem(f"it has fields nobody knows: {', '.join(sorted(unknown))}")
    if not REPOSITORY.fullmatch(text(table, "repository")):
        raise Problem("`repository` must be an address like https://github.com/you/mochi-clock")
    if not COMMIT.fullmatch(text(table, "commit")):
        raise Problem("`commit` must be a full commit, 40 lowercase letters and digits")
    return table


# Reading a repository.


class Repository:
    """The files of a repository at one commit, without checking them out."""

    def __init__(self, folder, url, wanted):
        self.folder = folder
        self.git("init", "--quiet", "--bare")
        self.git("fetch", "--quiet", "--depth", "1", url, wanted)
        self.commit = self.git("rev-parse", "FETCH_HEAD^{commit}").strip()
        self.files = set(self.git("ls-tree", "-r", "-z", "--name-only", self.commit).split("\0")) - {""}

    def git(self, *args):
        # Only https, no questions, and none of this machine's own settings.
        quiet = {
            "GIT_ALLOW_PROTOCOL": "https",
            "GIT_ASKPASS": "",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
            "GIT_TERMINAL_PROMPT": "0",
        }
        try:
            done = subprocess.run(
                ["git", *args],
                cwd=self.folder,
                env=os.environ | quiet,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=180,
            )
        except subprocess.TimeoutExpired:
            raise Problem("its repository took more than three minutes to answer") from None
        if done.returncode:
            said = done.stderr.decode(errors="replace").strip()
            if "could not read Username" in said:
                raise Problem("there is no public repository at that address")
            if "not our ref" in said or "couldn't find remote ref" in said:
                raise Problem("its repository doesn't have that commit")
            raise Problem(f"git: {said.splitlines()[-1] if said else 'it failed'}")
        return done.stdout.decode(errors="replace")

    def read(self, path):
        return self.git("show", f"{self.commit}:{path}")


def opened(url, wanted, look):
    """What `look` finds in the repository at `url`."""
    with tempfile.TemporaryDirectory(prefix="bento-") as folder:
        return look(Repository(folder, url, wanted))


def manifest(repository):
    """What a repository holds, a kind and its manifest."""
    for kind, name in MANIFESTS.items():
        if name in repository.files:
            try:
                return kind, tomllib.loads(repository.read(name))
            except tomllib.TOMLDecodeError as error:
                raise Problem(f"{name}: {error}") from None
    raise Problem(f"its repository has no {', '.join(MANIFESTS.values())} at its root")


def license_in(repository):
    """The license in LICENSE, for the common ones."""
    names = sorted(name for name in repository.files if re.match(r"(LICEN[SC]E|COPYING)", name, re.I) and "/" not in name)
    head = repository.read(names[0])[:1200].lower() if names else ""
    known = [
        ("MIT", ["mit license"]),
        ("MIT", ["permission is hereby granted, free of charge"]),
        ("Apache-2.0", ["apache license", "version 2.0"]),
        ("AGPL-3.0-or-later", ["gnu affero general public license", "version 3"]),
        ("LGPL-3.0-or-later", ["gnu lesser general public license", "version 3"]),
        ("GPL-3.0-or-later", ["gnu general public license", "version 3"]),
        ("GPL-2.0-or-later", ["gnu general public license", "version 2"]),
        ("MPL-2.0", ["mozilla public license", "2.0"]),
        ("Unlicense", ["free and unencumbered software released into the public domain"]),
        ("ISC", ["permission to use, copy, modify, and/or distribute this software"]),
        ("BSD-3-Clause", ["redistribution and use in source and binary forms"]),
    ]
    return next((name for name, words in known if all(word in head for word in words)), None)


def plugin_details(table, files):
    """What a plugin's manifest says about where it shows and what it runs."""
    offers = rows(table, "contributions")
    views, backend = section(table, "views"), section(table, "backend")
    folder = text(views, "dir", "")
    if not folder:
        has = lambda name: any(file.startswith(name + "/") for file in files)
        folder = "qml" if has("qml") and not has("views") else "views"
    folder = posixpath.normpath(folder)
    drawn = {posixpath.splitext(file)[1] for file in files if posixpath.dirname(file) == folder}
    if ".qml" in drawn and ".json" not in drawn and not texts(views, "native"):
        raise Problem("its views are QML, which Mochi stopped drawing in 0.5: port them to .json views")
    cards = [each for each in offers if (each.get("target"), each.get("kind")) == ("control-center", "card")]
    places = [f"{text(each, 'target')}/{text(each, 'kind')}" for each in offers]
    if section(table, "bubbles"):
        places.append("bubble")
    starts = text(backend, "exec") if backend else ""
    return {
        "icon": next((text(each, "icon") for each in cards + offers if each.get("icon")), ""),
        "adds": list(dict.fromkeys(places)),
        "starts": starts,
        "build": text(backend, "build", ""),
        "flake": "flake.nix" in files,
        "built": bool(starts) and posixpath.normpath(starts) in files,
        "needs": texts(backend, "needs"),
        "reads": texts(section(table, "uses"), "state"),
        "replaces": texts(views, "overrides"),
        "actions": [text(each, "name") for each in rows(table, "actions")],
    }


def theme_details(table, _files):
    sides = {side: section(table, side) for side in ("dark", "light")}
    if not any(sides.values()):
        raise Problem("a theme needs [dark], [light] or both")
    return {side: {role: text(colors, role) for role in colors} for side, colors in sides.items()}


def bento_details(table, files):
    themes = (re.fullmatch(r"themes/([^/]+)/mochi-theme\.toml", file) for file in files)
    return {
        "plugins": sorted(section(table, "plugins")),
        "themes": sorted(found[1] for found in themes if found),
    }


DETAILS = {"plugin": plugin_details, "theme": theme_details, "bento": bento_details}


def pictures(package, about, repository):
    """The package's screenshots as addresses: the ones it names, or the
    pictures its repository calls screenshots."""
    url = package["repository"].removesuffix(".git")
    if not url.startswith("https://github.com/"):
        return []
    named = texts(package, "screenshots") or texts(about, "screenshots")
    for name in named:
        if name not in repository.files or not PICTURE.search(name):
            raise Problem(f"`screenshots`: {name} isn't a .png, .jpg or .webp in its repository")
    found = named or sorted(
        name for name in repository.files if PICTURE.search(name) and re.search(r"(^|/)screenshots?\b", name, re.I)
    )
    base = url.replace("https://github.com/", "https://raw.githubusercontent.com/")
    return [f"{base}/{repository.commit}/{urllib.parse.quote(name)}" for name in found[:6]]


def describe(name, package, repository):
    """A package for the index, and what its own files say about it."""
    kind, table = manifest(repository)
    about = section(table, kind)
    try:
        if text(about, "id") != name:
            raise Problem(f"its id is {about['id']!r}, so the file must be packages/{about['id']}.toml")
        if not text(about, "name"):
            raise Problem("`name` is empty")
        current = version(about)
        oldest = version(about, "mochi") if kind != "plugin" else MOCHI
        details = DETAILS[kind](table, repository.files)
        homepage = text(about, "homepage", "")
    except Problem as problem:
        raise Problem(f"{MANIFESTS[kind]}: {problem}") from None
    owner = urllib.parse.urlsplit(package["repository"]).path.split("/")[1]
    entry = {
        "kind": kind,
        "name": text(about, "name"),
        "description": text(about, "description", ""),
        "repository": package["repository"],
        "maintainers": texts(package, "maintainers") or [owner],
        "license": text(package, "license", "") or license_in(repository) or "unknown",
        "tags": texts(package, "tags"),
        "homepage": homepage if homepage.startswith("https://") else "",
        "screenshots": pictures(package, about, repository),
        "release": [
            {"version": current, "commit": repository.commit, "mochi": version(package, "mochi", oldest)}
        ],
    }
    return tidy(entry), tidy({"version": current} | details)


def tidy(table):
    """Without the empty fields."""
    return {key: value for key, value in table.items() if value}


def withdraw(package, entry):
    """Marks the releases the package file withdraws."""
    for each in rows(package, "withdrawn"):
        commit = text(each, "commit")
        if not COMMIT.fullmatch(commit):
            raise Problem("[[withdrawn]] `commit` must be a full commit")
        mark = {"malicious" if each.get("harmful") else "yanked": text(each, "reason")}
        listed = next((release for release in entry["release"] if release["commit"] == commit), None)
        if listed:
            listed.update(mark)
        else:
            entry["release"].append({"version": version(each), "commit": commit, "mochi": MOCHI} | mark)


# The commands.


def published():
    """The index that is online, for the registry GitHub Actions runs this in."""
    owner, _, name = os.environ.get("GITHUB_REPOSITORY", "").partition("/")
    if not name:
        return {}
    try:
        with urllib.request.urlopen(f"https://{owner.lower()}.github.io/{name}/index.json", timeout=30) as answer:
            return json.load(answer)
    except (OSError, ValueError):
        return {}


def read(path, online):
    """A package for the index, its details, and what to say about it."""
    package = load(path)
    note = ""
    try:
        look = lambda repository: describe(path.stem, package, repository)
        entry, details = opened(package["repository"], package["commit"], look)
        if entry["license"] == "unknown":
            note = "no LICENSE file says which license it has, so add one, or `license` to the package file"
    except Problem as problem:
        # A repository that doesn't answer keeps what it had.
        entry = online.get("packages", {}).get(path.stem)
        if not entry or all(release["commit"] != package["commit"] for release in entry["release"]):
            raise
        details = online.get("details", {}).get(path.stem, {})
        note = f"{problem}. It stays as it was"
    withdraw(package, entry)
    return entry, details, note


def every(paths, online):
    """Reads packages side by side, saying how each went."""
    entries, failed = {}, []
    with ThreadPoolExecutor(16) as pool:
        jobs = [(path, pool.submit(read, path, online)) for path in paths]
    for path, job in jobs:
        try:
            entry, details, note = job.result()
        # Whatever is wrong with one package, the others are listed.
        except Exception as problem:
            failed.append(path.stem)
            say("error", path, problem if isinstance(problem, Problem) else repr(problem))
            continue
        entries[path.stem] = entry, details
        print(f"{path.stem} {entry['release'][0]['version']}: {entry['name']}, a {entry['kind']}")
        if note:
            say("warning", path, note)
    return entries, failed


def say(level, path, message):
    if os.environ.get("GITHUB_ACTIONS"):
        safe = str(message).replace("%", "%25").replace("\r", " ").replace("\n", " ")
        print(f"::{level} file=packages/{path.name}::{path.stem}: {safe}")
    else:
        print(f"{level}: packages/{path.name}: {message}")


def files(names):
    if not names:
        return sorted(PACKAGES.glob("*.toml"))
    paths = [PACKAGES / f"{Path(name).stem}.toml" for name in names]
    for path in paths:
        if not path.is_file():
            raise Problem(f"there is no packages/{path.name}")
    return paths


def index(options):
    entries, failed = every(files([]), published())
    result = {
        "format": 1,
        "packages": {name: entry for name, (entry, _) in entries.items()},
        "details": {name: details for name, (_, details) in entries.items()},
    }
    out = Path(options.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nWrote {out} with {len(entries)} packages.")
    if failed:
        raise Problem(f"left out: {', '.join(failed)}")


def check(options):
    _, failed = every(files(options.ids), {})
    if failed:
        raise Problem(f"these can't be listed yet: {', '.join(failed)}")


def add(options):
    url = re.sub(r"^(git@|ssh://git@)([^:/]+)[:/]", r"https://\2/", options.repository.strip())
    url = url.rstrip("/").removesuffix(".git")
    if not REPOSITORY.fullmatch(url):
        raise Problem("give the repository's address, like https://github.com/you/mochi-clock")

    def look(repository):
        kind, table = manifest(repository)
        name = text(section(table, kind), "id")
        if not ID.fullmatch(name):
            raise Problem(f"its id is {name!r}: use lowercase letters, digits, - and _")
        package = {"repository": url, "commit": repository.commit}
        return name, repository.commit, describe(name, package, repository)[0]

    name, commit, entry = opened(url, options.commit or "HEAD", look)
    path = PACKAGES / f"{name}.toml"
    tags = [tag.strip().lower() for tag in options.tags.split(",") if tag.strip()]
    now = entry["release"][0]["version"]
    if path.exists():
        listed = load(path)
        if listed["repository"].removesuffix(".git").lower() != url.lower():
            raise Problem(f"{name} is listed already, from {listed['repository']}: pick another id")
        if listed["commit"] == commit:
            print(f"packages/{path.name} is at the newest commit already, {now}.")
            return
        old = path.read_text(encoding="utf-8")
        if "release" in tomllib.loads(old):
            # Written by Mochi 0.5.0: from now on it's in the short format.
            path.write_text(written(url, commit, tags or texts(listed, "tags")), encoding="utf-8")
        else:
            path.write_text(re.sub(r'(?m)^commit\s*=.*$', f'commit = "{commit}"', old, count=1), encoding="utf-8")
        print(f"packages/{path.name} moves to {now}, commit {commit[:10]}.")
    else:
        path.write_text(written(url, commit, tags), encoding="utf-8")
        print(f"Wrote packages/{path.name}: {entry['name']} {now}, a {entry['kind']}.")
    if entry["license"] == "unknown":
        print("No LICENSE file says which license it has: add one to its repository, or `license` to this file.")
    print(f"Title of the pull request: {name} {now}")


def written(url, commit, tags):
    lines = [f'repository = "{url}"', f'commit = "{commit}"']
    if tags:
        lines.append(f"tags = {json.dumps(tags, ensure_ascii=False)}")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description="Mochi's list of plugins, themes and bentos.")
    commands = parser.add_subparsers(required=True, metavar="command")
    command = commands.add_parser("add", help="list a repository, or move it to its newest commit")
    command.add_argument("repository", help="like https://github.com/you/mochi-clock")
    command.add_argument("--tags", default="", help="words people search for, like time,widget")
    command.add_argument("--commit", help="a commit other than the newest one")
    command.set_defaults(run=add)
    command = commands.add_parser("check", help="read packages as the index will, all of them without ids")
    command.add_argument("ids", nargs="*")
    command.set_defaults(run=check)
    command = commands.add_parser("index", help="write the index Mochi downloads")
    command.add_argument("out", nargs="?", default="site/index.json")
    command.set_defaults(run=index)
    options = parser.parse_args()
    try:
        options.run(options)
    except Problem as problem:
        sys.exit(f"error: {problem}")


if __name__ == "__main__":
    main()
