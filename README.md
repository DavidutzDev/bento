# Bento

The plugins, themes and bentos you can install from [Mochi](https://github.com/DavidutzDev/mochi). In the shell, open Settings, then Bento, and click Install. In a terminal:

```sh
mochi bento search
mochi bento add chrono
```

A theme changes colors, and can change fonts and shapes too. A bento is a whole setup, with settings, widgets, a theme and the plugins it needs. A plugin is a program that runs on your computer with your rights.

Someone who looks after this list approves each package by hand. That isn't a code review, so nobody here has checked what a plugin's code does. Mochi links to the repository of every package: have a look before you install a plugin from someone you don't know.

## Add yours

You need a public repository with a `mochi-plugin.toml`, `mochi-theme.toml` or `mochi-bento.toml` at its root. Then have an AI agent list it, by giving it this:

> Add https://github.com/you/mochi-clock to Bento, following https://github.com/DavidutzDev/bento/blob/main/AGENTS.md

To do it yourself, fork this repository and run this in your fork, with Python 3.11 or newer. Commit the file it writes and open a pull request.

```sh
python3 bento.py add https://github.com/you/mochi-clock --tags time,widget
```

In Mochi newer than 0.5.0, `mochi bento publish --tags time,widget` in your own repository does all of that, pull request included.

Once the pull request is merged, people see the package in Mochi within a few minutes.

## Release an update

Raise `version` in your manifest, push, and do the same again. The command moves `commit` in your package's file to your newest one, and that line is the whole pull request. People who have your package get the update in Mochi.

## A package file

`packages/chrono.toml` says where the code is and which commit of it people get. The file is named after the `id` in the manifest.

```toml
repository = "https://github.com/Xonex5/mochi-clock"
commit = "c7cec6ad49db6b4d2a26e5d42cc51e8b3c8e11be"
tags = ["time", "timer", "stopwatch"]
```

The name, the version, the description, the icon and everything else come from the repository at that commit. These fields are optional:

| Field | What it says | Without it |
| --- | --- | --- |
| `tags` | Words people search for | None |
| `screenshots` | Pictures in the repository, like `["docs/one.png"]` | The `.png`, `.jpg` and `.webp` files with `screenshot` in their name |
| `mochi` | The oldest Mochi a plugin works with | `0.5.0` |
| `license` | Its SPDX name, like `MIT` | What the LICENSE file says |
| `maintainers` | GitHub names, like `["Xonex5"]` | The owner of the repository |

## For maintainers

Merging a pull request is all there is to do. The merge starts [Publish](.github/workflows/publish.yml), which writes the index and puts it online at <https://davidutzdev.github.io/bento/index.json>. If a package can't be read, the others are published without it, and the run fails with the reason.

To look at a pull request, open the link to the code in it. For an update, compare the two commits at `https://github.com/<owner>/<repository>/compare/<old commit>...<new commit>`.

To take a release back, add this to the package's file, and Mochi stops offering it. People who have it see the reason.

```toml
[[withdrawn]]
version = "0.3.0"
commit = "c7cec6ad49db6b4d2a26e5d42cc51e8b3c8e11be"
reason = "It fills the disk with logs"
```

With `harmful = true`, Mochi also refuses to start it where it's installed. To take a whole package off the list, delete its file.
