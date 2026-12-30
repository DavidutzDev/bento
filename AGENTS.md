# Adding a package to Bento

These steps list one plugin, theme or bento for Mochi, or update one that is listed. Send one pull request per package. Change only its file in `packages/`.

## Before you start

The package's own repository must be public on the web, with its work pushed, and have at its root one of:

- `mochi-plugin.toml`, for a plugin. Its views are `.json` files or a native crate. Mochi 0.5 no longer draws QML views.
- `mochi-theme.toml`, for a theme.
- `mochi-bento.toml`, for a bento.

[Mochi's documentation](https://davidutzdev.github.io/mochi/) explains each manifest. In the manifest, `id`, `name`, `version` and `description` are what people see in Mochi, so check them. A `LICENSE` file belongs in the repository, and so do screenshots, as `.png`, `.jpg` or `.webp` files with `screenshot` in their name.

If Mochi is installed, `mochi bento check` in the package's directory reads it the way Mochi will.

## Steps

You need `git`, Python 3.11 or newer, and `gh` logged in to the author's account.

1. Fork and clone the registry, and start a branch from its newest state. An account that owns the registry can't fork it: clone it instead, and use `origin` where these steps say `upstream`.

   ```sh
   gh repo fork DavidutzDev/bento --clone --default-branch-only
   cd bento
   git fetch upstream
   git switch -c <id> upstream/main
   ```

2. Write the package's file. The same command adds a new package and updates a listed one. For an update, raise `version` in the package's manifest and push first.

   ```sh
   python3 bento.py add https://github.com/<owner>/<repository> --tags <word>,<word>
   ```

   It names `packages/<id>.toml` after the manifest's `id`, pins the newest commit, and prints a title for the pull request. If it ends with an error, fix what it says in the package's repository, push, and run it again.

3. Read the file back as the index will. It must print the package's name and version, with no error.

   ```sh
   python3 bento.py check <id>
   ```

4. Commit that one file and open the pull request.

   ```sh
   git add packages/<id>.toml
   git commit -m "<id> <version>"
   git push -u origin <id>
   gh pr create --repo DavidutzDev/bento --title "<id> <version>" --body "<body>"
   ```

   The body answers the questions in `.github/pull_request_template.md`: what the package does, a link to its code at the pinned commit, and for a plugin what it runs, downloads or reads on the computer. Say whether it was run in Mochi. Write only what you checked.

A maintainer merges it by hand. No check runs on the pull request, and the index is rebuilt after the merge.

## Rules

- Get the author's agreement before you open the pull request. It is public and in their name.
- Pin a commit that is pushed to the package's own repository, in full, with 40 characters.
- Leave out fields that the manifest already gives. The table in `README.md` lists the optional ones.
- Never change another package's file, `bento.py` or the workflow in the same pull request.
