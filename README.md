# callboard

One command that checks a project's code — its tests and check tools, all at once on a live board — and, for an app
on a TrueNAS, copies the code there and restarts it. The same checks are the project's **gates** (push, merge,
release), run by hand, by a git hook or on GitHub, and a **UI** in your browser shows each run and what every tool found.

It needs Python 3.15 and bash; nothing from PyPI.

The name: a callboard is the notice board by a theatre's stage door, the one place the whole company checks before the
show — who has signed in, the day's calls, the stage manager's notes. Nothing goes on until the board says so.

## Install (once on a computer)

```sh
git clone https://github.com/drsassafras/Callboard ~/Code/Callboard
mkdir -p ~/bin
ln -sf ~/Code/Callboard/bin/callboard ~/bin/callboard   # ~/bin must be on your PATH
```

A project finds the install by `CALLBOARD_HOME` (callboard sets it for every check it runs), else by the `callboard` on
your PATH. `callboard home` prints where it is.

## Use it in a project

Nothing sets callboard up by itself: a project has it because someone ran `callboard init` there, and `callboard remove`
takes it out of a checkout again.

```sh
cd ~/Code/my-project
callboard init            # writes callboard.toml from the tests and checks it finds (Python, Node, Go, shell scripts,
                          # workflows, Dockerfiles), to commit, and offers the pre-push hook
callboard init --local    # this computer's alone: callboard.local.toml, never committed, no hook
callboard                 # the checks, on the board
callboard ui              # the same in your browser
callboard gate push       # the checks as a git push is held here: by the gate its branch belongs to (merge: a pull request; release: a tag)
callboard --focus stable  # a run by hand, coloured as the Stable gate holds it (dev, release likewise)
callboard focus           # the focus a run by hand has here, and why; `callboard focus stable` pins one, `focus auto` unpins
callboard config show     # every integration's rules as they stand for this code
callboard tool typecheck  # one of callboard's own tools, in the project you're in (buildcheck, webcheck, coverage…)
callboard install-missing # what the Environment block says is missing, put here: .venv with pyproject.toml's
                          # [dependency-groups] dev, and the tools the last test run needed (i on the board);
                          # --dry-run says what it would do, and where, with nothing changed
```

Two files, either of which may say anything the other may:

- **`callboard.toml`**, at the project's root and committed, travels with the project: what's checked and what each finding
  is held to (a failure, a warning, a note, or off) at each gate it runs at. The gates — the pre-push
  hook, `callboard gate …`, GitHub — read this file alone, so what's pushed is held to what's committed.
- **`callboard.local.toml`**, beside it, is this computer's own: laid over `callboard.toml` table by table (what it sets
  wins) for your board and UI, never committed (`init --local` lists it in `.git/info/exclude`) and never read by a gate.

Each integration's rules are a table per gate (`[coverage.dev]`, `[coverage.release]`). A rule is a failure, a warning,
a note or off, and a number may be both (`changed = {fail = 90, warn = 95}`: under 90 a failure, under 95 a warning).
The UI's Integrations
page sets all of this; its Gates page shows the whole picture, installs the hook and switches GitHub on
(`.github/workflows/gates.yml`, written from `callboard/gates.yml`).

A setting whose values are the project's own (the previews' Dockerfile and its ARGs, the test classes that need the
image, the packages and modules the tests look for, the dependencies' files, the web folder's pages…) is picked there,
not typed: the page offers what callboard found in the project (`callboard/detect.py`), each with where it was found,
and keeps a box for a value of your own. What's newly found is raised at the top of the Integrations page until it's
used or ignored (`[ignored.<id>]` keeps what was turned down: `image_packages = ["openssl"]`, the local file's added to
the project's), and so is a value the project no longer has (a test class renamed).

**Dev, Stable, Release.** A gate is where the code is in its life. Each lists what belongs to it: branches, by name or
pattern, and kinds of tag (`[tags]`' release, freeze, preview, alpha).

```toml
[gate.dev]
branches = ["dev"]            # and every branch no other gate lists
tags = ["alpha"]
github = ["pull_request"]     # the git events GitHub runs at this gate

[gate.stable]
branches = ["main"]
github = ["push", "pull_request"]

[gate.release]
tags = ["release", "freeze", "preview"]
warn_tags = ["preview"]       # a beta: the Release rules, failures shown as warnings
github = ["tag"]
```

A branch or a tag is matched against Release first, then Stable, then Dev; a gate with nothing listed isn't used. A
push, a pull request (the branch it's going into) or a tag is held to the rules of the gate it belongs to, and GitHub
runs it only where that gate's `github` lists the event; a push and a pull request are separate checks. The gates
cascade, Dev first: `[coverage.dev]`, `[coverage.stable]`, `[coverage.release]`, each saying only what it changes
(stricter, looser, or `"off"`), and an integration is at every gate from the first it has a table for. A rule is a
level and nothing more. A rule may opt out of git: `errors = {level = "fail", git = false}` holds when you run the checks by hand or on the board, but no push, pull request or tag holds it, and a check whose every rule at a gate opts out isn't run at that gate's git events (Build Validation's rules start opted out: GitHub's own build says whether it builds there). Three starting
points cover most projects, and `callboard init` picks the one that fits the repository's branches: one branch and its
tags; a main branch that's stable, released by tag; release lines of their own (`release/*`). The Gates page sets what
belongs to each gate and ticks the git events; the pre-push hook checks a push against its branch's gate before it
leaves. The hook keeps where callboard was, and your PATH, when it was installed, since a git app (GitHub Desktop, Fork, Tower…) runs hooks without your shell's PATH; after moving callboard or changing your PATH, `callboard hook install` brings the hook up to date. A project with no `[gate]` tables has the Dev gate alone.

A rule is never said again the same as it's handed (a save takes it out), and an empty table (`[unit.stable]`) holds
everything it's handed. The local file and your standard follow the project's gates: what they say at one gate holds at
the later ones too, and still only ever stricter. `callboard.local.toml` may give a project's integration a
`[<id>.dev]` of its own; a gate's run never reads it.

**The focus.** One run says how every gate holds what it found. The blocks are coloured by the run's **focus**, and each check's title
row ends with the gates' letters (D S R) in the colour of their verdict on the same run: nothing is run twice,
each tool judges what it measured once more with each gate's rules. A grey letter is a verdict that isn't known (a
command of your own that only exits, or a tool that measures differently at that gate); a grey dot, a gate the check
isn't at. The focus is, first match: `--focus <gate>`; the one pinned (`callboard focus <gate>`, kept in
`callboard.local.toml`'s `[gates] focus`); for a tag's code (`callboard release`, `beta`), the gate its kind of tag
belongs to; else the gate the branch belongs to; Dev outside a git checkout. The header always says it and why. With
Stable or Release as the focus the run is that gate's verdict on the code as it is (`callboard.toml` alone), and the
checks that aren't that gate's still run, shown grey, for their lights. `g` on the board looks at the same run as the
next gate holds it; in the UI, click a dot (the address keeps it: `?as=stable`).

Each outside tool an integration runs (Ruff, pyright, Stylelint, pytest …) has a few of its own settings on that page
too, opened by the arrow beside its name. They follow the same rule as the gates: the stricter setting holds, and no
file loosens what another set.

- The **project's** are the tool's own file (`ruff.toml`, `package.json`'s `"stylelint"`, `pytest.ini` …), which the
  Project tab writes, so the project's own runs of the tool hold the same. A tool with no settings file of its own
  (go vet, go test, axe-core) and a setting a tool only takes as a flag (ShellCheck's and bandit's severity) are kept
  in `callboard.toml` instead; `callboard.toml` says nothing else of a tool.
- **`callboard.local.toml`** and **my standard** say `[<id>] <setting>` and are laid over the project's when callboard
  runs the tool. A switch can be turned on, a ladder moved to a stricter step (drawn looser on the left, stricter on the
  right), a list of what's checked added to, and a list of what's left out only shortened: a page says what it takes
  away as `<setting>_drop`. A fact about the code (its target Python, the shell its scripts are for) is the project's,
  else the first file's that says one.
- A value that's looser than what holds isn't used. The page won't save one to `callboard.local.toml`; my standard
  may keep one (it's for every project) and the page shows it isn't in use here. A run says each one it leaves out.
- Where a key of the tool's own file can undo what a stricter page asks (mypy's `allow_untyped_defs` under Strict
  mode), the page says "May be overridden" beside the setting. Those keys are tried against each tool at its pin by the
  suite, and tried again whenever a tool moves to a new major release.

| The project… | has | hook |
|---|---|---|
| is set up to ship (`callboard init`) | `callboard.toml`, committed | yes, if you say so |
| is set up here only (`callboard init --local`) | `callboard.local.toml` alone: nothing of callboard's in git | no: there's no gate |
| came with callboard (a clone) | the `callboard.toml` it came with | `callboard init` offers it (git never copies a hook) |
| came with it, and you want more | both: `callboard init --local` adds yours | yes; it holds the committed rules only |

An integration names the commands it runs (`requires = ["go"]`): one that isn't installed on this computer is said by
name in its block. `[config]` also names the project's Python package (`package`, for Coverage), its version file and
its cache folder (`cache`: `~/.cache/<name>`).

**Tour**, the copy to a remote system and its restart, is a project's choice: a `[tour]` table in either file. What
the remote is comes from a **formula** (`callboard/tour.py`): one TOML file for a kind of system, saying which settings a
project may give, where the files go, and the command for each step after the copy (a check before anything restarts,
the restart, and what's asked until the remote is back). `[tour] formula = "home-assistant"` is a Home Assistant
integration's whole Tour where the box answers at `homeassistant.local` (the domain is read from its `manifest.json`;
`host`, `user`, `port`, `config` say otherwise). No formula named is `truenas-app`, as a `[tour]` always was (`host`,
`user`, `port`, `app`, `web_port`, `dest`, `paths`, `exclude`).

```sh
callboard tool tour list         # the formulas here, each supported (and on what), experimental or custom
callboard tool tour show         # this project's Tour as it resolves: every command a push would run, nothing run
callboard tool tour check FILE   # a formula of your own, held to the format
```

A project that pushes to more than one remote names each, `[tour.remotes.<name>]`. What `[tour]` says is every
remote's (where its formula has that setting), a remote's own table says otherwise, and each can have its own formula;
where each is reached from this computer goes in `callboard.local.toml` under the same name:

```toml
[tour]                       # callboard.toml
formula = "truenas-app"
paths = ["app", "compose.yaml"]
default = "nas"              # where a push goes when none is named (left out: the first one that's on)
[tour.remotes.nas]
app = "myapp"
dest = "/mnt/tank/apps/myapp"
[tour.remotes.nas2]
app = "myapp"
dest = "/mnt/pool/apps/myapp"

[tour.remotes.nas]           # callboard.local.toml
host = "192.168.4.10"
[tour.remotes.nas2]
host = "192.168.4.11"
```

```sh
callboard push local --to nas2   # that remote (restart and status take --to as well)
callboard push local --to all    # each remote that's on, in turn (--to nas,nas2: those); the checks run with the first
callboard tool tour show --to nas2
```

A check's board has this run's remote in its Sync block (p pushes it) and a grey block for each of the others, saying
how it stands and how to push it; one that's out of sync or out of reach fails nothing. `enabled = false` in a remote's
table keeps its settings, off. A `[tour]` that names no remotes is one remote, as before.

The UI's Integrations page lists the Tour too, last under Release and delivery: tick it to set one up (the formula that
fits the project is named), and its panel has the formula, its settings and, as saved, every command a push would run.
Where the remote is and who signs in (`host`, `user`, `port`) are saved to `callboard.local.toml`, this computer's; the
rest to `callboard.toml`. Unticked, the table is kept with `enabled = false`: no Tour, nothing pushed or asked.

A formula is data in a closed format: a step's command is a list of plain words, never a shell line, and every setting
is held to its type, so nothing in one can be read as a second command or reach outside its folder. The ones callboard
ships are in `callboard/formulas/`; your own go in `~/.config/callboard/formulas/` (shown as custom: a cloned
repository can't bring one). A project without a Tour runs its checks alone and asks no remote anything.

## What's here

| Path | What it is |
|------|------------|
| `bin/callboard` | The command: the sync to a TrueNAS app, and the run of the checks. |
| `callboard/policy.py`, `starter.toml` | `callboard.toml`, read: the integrations, each one's gates and the rules it's held to there. The starter file `callboard init` writes. |
| `callboard/plan.py`, `board.py`, `progress.py` | The plan of a run, the board that draws it, the progress bar and result line every tool shares. |
| `callboard/catalog.toml`, `catalog.py` | The catalogue: every integration callboard knows, what it is and why one would want it. The UI's Integrations page lists them with the project's own, each ticked on the board or not, opened for its tools, its rules and its place on the board; a new tool belongs here. Each entry says whether it applies to the project (`applies`): found (what `callboard init` adds), fits (what it would work on is here: `install.py`'s `fits`, yours to tick), always, or not. The page opens on **This project**: the ones that don't apply, and that `callboard.toml` hasn't got, are put away in one last row that opens them, each with what was looked for (a search finds them too). One the file has, on or off, is never put away. Hide it here puts one away whatever was found (`[catalog] hide = ["i18n"]`, either file's); ticking it brings it back. `callboard init` names the ones that fit after what it wrote. |
| `callboard/pins.py` | The check tools' pins kept current: `callboard tool pins` says each one's newest release (npm, PyPI, GitHub), `--move` moves the patch and minor steps (a major by name), and the Integrations page has an Update button on each tool. |
| `callboard/install.py` | `callboard init` and `callboard remove`: what a project has, found; the two files written; the hook. |
| `callboard/gate.py` | The gates, and what GitHub runs of them. |
| `callboard/checks.py`, `tools.toml` | What every check tool shares: each tool at one pinned version (a project's own `dev/tools.toml` wins), fetched once, its findings said one way. |
| `callboard/typecheck.py`, `buildcheck.py`, `coverage.py` | Code Validation (pyright and Ruff, each on unless set false: `[types] ruff = false`; mypy an option a project ticks: `[types] mypy = true`; go vet on where there's a go.mod, at the project's own Go: `[types] govet`), Build Validation (ShellCheck, actionlint, hadolint), Coverage. |
| `callboard/webcheck.py`, `webcheck.js` | DHTML: the web's CSS, scripts and pages — Stylelint (as written, and as the oldest target browsers get it), ESLint, TypeScript where there's a jsconfig, html-validate, and axe-core's accessibility check where it's ticked (`[dhtml] axe = true`: it needs a browser). The targets and each tool's settings are the project's package.json's (`browserslist`, `graceful`, `stylelint`, `eslint`, `htmlvalidate`); a tool that package.json names is the project's own install, else each is fetched at its pin. `[dhtml] folders` says where the web's files are, `[dhtml] plan` a command of the project's that names what else to check (pages as the app draws them, the pages axe-core draws). |
| `callboard/previews.py` | Previews: the project's tests on what comes next — the next Python, and the pre-releases of the packages it names (`[future] interpreter`, `prereleases`), every deprecation an error — in an environment of its own, run by the Unit Tests' runner. A project with a route of its own runs that instead: `callboard tool previews -- <its command>`. |
| `callboard/previewsimage.py` | Previews for a project whose product is an image (`[future] image = "Dockerfile"`): the image built on the next Python's pre-release and, in place of each tool's pin, upstream's newest pre-release (the tools the Dependencies list in a Dockerfile `ARG`; Node, the web's npm packages and a source snapshot where the project names them), the tests run inside it by the Unit Tests' runner — those that need no tools on the plain Python image while it builds — then the classes the project names for this computer. The build and each container's tests have their place among the computer's workers (`callboard/budget.py`'s `Lender`), after the Unit Tests'. |
| `callboard/previewsha.py` | Previews for a Home Assistant integration (a `custom_components/<domain>/manifest.json`, with no `[future] prereleases` or `image` of its own): its tests on Home Assistant's newest release, the beta ahead of it and the oldest it says it works with (`hacs.json`), each in an environment of its own with the test kit made for that version (Home Assistant's `pytest-homeassistant`, or the `pytest-homeassistant-custom-component` that pins it), then in Home Assistant's own beta and dev images, where Home Assistant is also started with the integration and the config entry in `tests/fixtures/config_entry.json` (`[future] entry`). The versions are asked of PyPI and the images pulled once a day; nothing is set. A deprecation warning raised in the integration's own modules is an error, an error or warning Home Assistant logs of it at start a failure or a warning, and a row that can't be set up (no Docker, no such Python) is not run, held as `[future] missing`. `callboard tool previews --row stable\|beta\|minimum\|image\|dev` runs one row. |
| `callboard/audit.py` | Security Audit: Ghostlight's report (`ghostlight check --json`) said as every check is, each finding held at the level `[audit]` gives its rule. Ghostlight is a program of its own, not on every computer: where it isn't, the Integrations page puts the Security Audit away with the ones that don't apply ("not on this computer"), and a run says so (it couldn't run, where a rule is held as a failure). |
| `callboard/release.py` | Release checks: the version a new X.Y.0 above what's released, or a fix to it (its next patch), and not tagged yet (`[config] version_file`: a `__version__`/`version` line, a JSON `"version"` key or a script's `NAME_VERSION=`; where the work lands on the release branch itself, only the release tags say what's released, and with none yet any X.Y.0 is the first), what the project's Translations, Coverage, Security Audit and Wardrobe hold at the release gate (each only where the project has it on: ticking Release checks starts their rules only then, and a gate's picker folds the rest away under "don't apply here"), the project's own checks (`[release] own_checks`: each `"Name: command"`, met where it exits 0), the tags (`tags`: the code's version's tags and the newest release tag on code whose version file says their version, the `version_also` files saying the version file's, the newest release tag on the release branch, and no version-like tag outside `[tags]`), the change notes (committed: a release is made of what's committed; each typed note's header right, no feature or breaking note on a `hotfix/` branch, and after the commit `[release] notes_from` names, every note typed and every commit carrying one, or a `Change-Note: none` trailer) and the manual items. A change note is a file under `changes/` whose header (TOML between `+++` lines) gives its `type` (`feature`, `fix`, `change`, `security`, `internal`), a one-line `summary`, and optionally `breaking` and an `area` (`[release] areas`). Its commands too: `callboard tool release alpha`, `start`, `candidate` (each refuses uncommitted or unpushed work; the UI's Gates page has a button for each kind of tag `[tags]` has, and for each bump step, in its Version card), `hotfix`, `tick`, `notes` (a section per type: breaking first, then security, new, fixed, changed; internal ones counted), `notes add <type> "<summary>"` (writes one; the Gates page can too), `message` (the commit message the uncommitted notes make, `<type>: <summary>` with `Change-Note:` trailers; shown with Copy on the Gates page; `callboard hook install` adds a commit-msg hook that fills in a message left empty or `.`), `bump [patch|minor|major|X.Y.Z]` (the version file and the `version_also` files moved together: when not said, what the typed notes since the last release suggest, from what's released: a breaking one a major (a minor below 1.0.0), a feature a minor, else a patch; with none typed, a patch on a `hotfix/` branch, else the next X.Y.0; refused where the Version check wouldn't take the new version, unless `--force`; the new version alone on stdout). |
| `callboard/i18n.py`, `iso639.py` | Translations: every translatable text found in the project's scripts, pages and Python, and each language's catalog (`<code>.json`) held to its target, CLDR's plural forms, BCP 47's codes and the quality checks. `[i18n]` says what the project is where the defaults don't fit: `catalogs`, `sources`, the calls a text goes through (`text_calls`, `marker_calls`, `plural_calls`, `python_calls`), `base`, `variants`, `languages`, `preview` (languages offered while still in progress: told how far they are, never held to a target or a release's rules), `spelling` (the base text's, `en-CA`: the `spellings` rule asks each variant's catalog to respell the words that variant spells another way). `callboard tool i18n status`, `sync`, `missing <code>` (a variant: what it still has to respell), `merge <code> <file>`, `quality`, `leftovers`. |
| `callboard/upkeep.py`, `cves.py` | Dependencies: each version the project pins against the newest release upstream, and the known vulnerabilities in them. It finds the npm packages (each `package.json`), the Python packages pinned with `==`, the project's own check tools (`dev/tools.toml`) and the Dockerfile's base images by itself; anything else is a line in `callboard.toml` (`[upkeep] also = ["ffmpeg: ARG FFMPEG from page:https://ffmpeg.org/releases/ /ffmpeg-(\\d+(?:\\.\\d+)+)\\.tar\\.xz/"]`: where its pin is, and where its releases are). Each part of a new version (major, minor, patch) has its own rule at each gate, its level how loud it is (off: nothing said), and is moved by itself where the gate's `move` takes it (`none`, `patch`, `minor` or `major`, each part with the ones under it: the Gates page shows it as Auto-upgrade on that part's line); `[upkeep] hold` keeps one package back (`4.x`, `4.17.x` or a version), at the `held` rule's level. The CVEs come from OSV, NVD and Trivy, are judged against what's moving, and are only ever a warning; `[upkeep] hold`, `decisions` and `images` are the project's own choices. `callboard tool upkeep --help` |
| `callboard/style.py`, `style-sample.js`, `still.js` | Wardrobe, the style guide: every look the app wears (each CSS rule, inline style, drawing, theme colour, font and shipped image) against the guide the maintainer approved; `sample` photographs what's new Before and After in each theme, `prepare` makes that sample ahead in the background (back at once, never an approval; pictures whose page, look, theme and every answer the page was given are unchanged are kept from the last sample), `review` is the page with the Approve buttons. What the app is, `callboard.toml`'s `[style]` says: its web folder (`web`, found by itself), the themes it can wear (`themes = ["classic/dark: Classic dark", …]`, `theme_file`, `theme_store`), the demo the pictures are taken of (`demo = "python3 tests/demo.py {port}"`), and the rest (`callboard tool style --help` lists each). |
| `callboard/tour.py`, `formulas/` | The Tour's formulas: what a kind of remote system is to the push (a TrueNAS app, a Home Assistant box), as data. `bin/callboard` runs the steps a formula says. |
| `callboard/unittests.py`, `testfeed.py` | Unit Tests for a project with no test runner of its own: its pytest suite, or unittest's, with the bar every run of tests has. A whole run saves its coverage where callboard.toml has a Coverage block (the Python programs its tests start counted too: `callboard/children/sitecustomize.py`). |
| `callboard/needs.py`, `envcheck.py`, `setup.py` | What a test needs from this computer (`@needs(package="pytest")`, `tool=`, `command=`): where it isn't here the test is held to `[unit] missing`, never a quiet skip. The Environment block (`callboard tool envcheck`) checks the project's Python against the version it supports, its development packages (pyproject.toml's `[dependency-groups] dev`) in its .venv, each integration's commands, and what the last test run was missing; `callboard install-missing` (i on the board) makes the .venv and installs or fetches it, and touches nothing else: not callboard, its settings, nor the code. Each project keeps its own record of what its tests were missing, so two projects sharing a cache never read each other's. After a run on a terminal, the board asks before installing, with setup's own plan (what it would install, and where; what it can't; what y and N do), and asks nothing when setup has nothing to do. |
| `callboard/devui.py`, `devui.html`, `devui.css`, `devpage.py` | The UI, and what the dev tools' pages share (this computer only, the browser that opened it only). |
| `callboard/notes.py` | Change notes and manual release items: what the Gates page shows and ticks. |
| `callboard/detect.py` | What a setting can be, found in the project: the values each setting tagged `detect` is offered on the Integrations page, which of them are new, ignored (`[ignored.<id>]`) or gone. |
| `callboard/schemas.py` | The rules of the kinds of check a project brings itself (its tests, its release checks…), for when its tool isn't there to say them. |
| `callboard/themekit.py` | The theme kit: Dionysus's themes (Classic and Dionysus, light and dark) as the dev apps wear them, made from its checkout's files, committed or not (uncommitted looks only once Dionysus's style guide has them; `--rev HEAD` for its last commit). `callboard tool themekit sync <folder>` writes a project's copy (Classic and Auto its defaults), `check [<folder>]` says whether it was edited by hand, is behind Dionysus, or was made from Dionysus work not committed yet (every kit in the project when no folder is named): one of Shared Code's sources. Callboard's UI and Ghostlight's page wear it. |
| `callboard/shared.py`, `templates.py`, `copies.py` | Shared Code: the code copied into a project from one source and kept in step, as one integration (`callboard tool shared`, its rules `test_missing`, `test_edited`, `test_behind`, `test_uncommitted`, `no_reason`): MyStandards' shared tests and libraries (else callboard's), and the theme kits. `callboard tool shared sync` writes every copy as its source has it. |
| `callboard/everywhere.py` | In every project: for a MyStandards checkout, each project beside it that keeps a copy of a template runs its own Code Validation (its `ruff.toml`, `pyrightconfig.json`, `[types]` and pins) on the templates as MyStandards has them, in a scratch project that links the project's code and writes the templates where it keeps them (the copy's folder, and the app's own copy its settings file's `"runtime"` names). MyStandards says no lint rules of its own: it's held to exactly what every project holds it to. A project is run again only when a template it keeps, a file that says its rules, my standard or callboard's Code Validation has changed since the last run (a fingerprint, kept in the cache); else its last verdict is said. Its rules are opted out of git: a push's checkout hasn't the other projects. |
| `callboard/websecurity.py`, `websecurity.toml` | Web Security: what the project's pages are held to against other sites and injected code, as one integration (`callboard tool websecurity`, its rules `not_held`, `no_reason`, `spare`, `not_run`). Each check is a shared test's (the secure headers', the safe writes' and the routes', read from the code; the page checks' that are about security, read from the record their tests keep of their last run), one thing a page is held to, on unless `callboard.toml` says why it's left out (`[templates.<name>.checks]`). The checks are in seven settings (where the headers come from, the instructions to the browser, what a page may load and run, the exceptions allowed, text from outside the page, cookies and requests, what can be asked), each setting's in groups by what they guard: its panel on Integrations sets each check, or a whole group, on or off, with one reason for what a setting leaves out, and every check has an info button saying why it matters and the reasons to leave it out (the words are `websecurity.toml`'s). A check with nothing to check without another goes with it (the shared tests' `template.toml`'s `[needs]`: the checks about the Content-Security-Policy need there to be one). With no run of the page checks kept it draws the pages once itself. Its page says how each check stands, how many pages conform, what the project lets in and which pages used it, what may build HTML (each Trusted Types policy the code makes, what it lets through and what it's handed), what can be asked (the level the project is at: Found, its routes the ones found by reading its code, or Declared, each route of its table with what it takes and changes, held at one door; callboard's own two pages are Declared: `callboard/routes_devui.json`, `routes_review.json`, `routes.py`), what can change data (each declared writer and what it changes, each write a read is let make and why: the safe writes, `MyStandards/templates/safewrites/README.md`), and the pages in groups. |
| `callboard/haquality.py`, `haquality.toml` | HA Quality Scale: a Home Assistant integration held to Home Assistant's Integration Quality Scale, as one integration (`callboard tool haquality`, its rules `not_met`, `todo`, `missing`, `no_reason`, `unknown`; its setting `tier`: bronze, silver, gold or platinum). The scale's rules are data (`haquality.toml`: each one's tier, what it asks, and its check where the code can be read for it); the project's own account of each is its `quality_scale.yaml`, in Home Assistant's format, in the integration's folder (done, exempt with a comment, or todo). A rule called done is read from the code where it has a check, and a rule about the documentation is looked for in the README and `docs/` (a heading that names it: that it's written up, never how well); the rest are taken as the file says. `callboard init` adds it where the project has an integration (a folder of `custom_components` with a `manifest.json` that names its domain). `callboard tool haquality init` writes the file to start from. The tests the scale asks for that are the same for every integration are a shared test (`callboard/templates/haquality/`, Shared Code's, asked only of a project with HA Quality Scale: its `template.toml`'s `fits`): the entry sets up, unloads, reloads and is removed cleanly, its entities are registered, named and in a device, its diagnostics tell no secret, each tried in Home Assistant's own test harness on the config entry the project's own tests already make, found by looking (a fixture named `mock_config_entry` or `config_entry`, else a function of its tests that returns a `MockConfigEntry` and can be called with nothing), so nothing is asked of the project; it can write one out in `tests/quality_scale.json` where it would sooner. |
| `callboard/mqtt.py`, `mqtt.toml` | MQTT Conformance: a project that speaks MQTT (a client, a broker, or a bridge that is both) held to the OASIS MQTT standard it speaks, as one integration (`callboard tool mqtt`, its rules `failing`, `untested`, `no_reason`, `unknown`, `fallback`, `news`; its settings `role`, `versions`, `sources`, `features` and `[mqtt.answers]`). The standard's rules are data (`mqtt.toml`): every mandatory numbered statement of MQTT 3.1.1 Plus Errata 01 (139) and of MQTT 5.0 (251), in the specification's own words, with who each binds (client, server, both) and the features it's about. What the project is, is found: its MQTT sources (code that builds the protocol itself, or uses an MQTT library; never its tests), its role, the versions it speaks (what its sources say and its tests cite) and the features it uses (a last will, a login, subscriptions, QoS 1 or 2, a kept session, topic aliases…). A rule is shown by a test that cites it, in its docstring, its body or a comment just above it: `[MQTT-3.1.2-2]` is 3.1.1's, `[MQTT5-3.1.2-2]` is 5.0's (the two versions give the same numbers to different rules), `[MQTT-3.1.2-13, -15]` two of one section. Each rule that binds the project is a requirement, its bar counting the ones met: tested; failing, where a test that cites it is among the ones that failed the last time the tests ran (what the Unit Tests keep, so it runs after them); untested; or not applicable — about a feature a client doesn't use, or answered with why (`[mqtt.answers] "MQTT5-3.3.4-6" = "why"`, or a feature's rules: `qos = "why"`). A server's rules are never a client's, a broker is held to every feature's, and where a library builds the packets the project is held to the rules that are the application's either way (topic names and filters, the client identifier, the QoS and RETAIN it asks for). A client that speaks two versions is held to falling back to the older (`[[fallback]]`: a refusal of the newer recognised, the retry on a new connection, only the older version's packets after it), each shown by a test marked `# mqtt: fallback <id>` (`# mqtt: fallback` alone: all three). A version of the standard newer than the ones spoken is said once, until `[mqtt.answers] "5.0"` answers it (`true` once it's spoken, or why not). `callboard tool mqtt list` prints every rule that binds the project and how it stands. `callboard tool mqtt spec` checks the standard itself: OASIS's library (its versions, each one's stages, its page's numbered statements, read once a day) against `mqtt.toml` — a new version, a new stage (an errata), a statement added, dropped or reworded is a warning, a page that couldn't be read is not checked (exit 2); Callboard's own board runs it (`[integrations.mqttspec]`, MQTT Spec Updates, in its `callboard.toml`). |
| `callboard/guides.py` | Other Software: instructions a project gives for other software (a NAS's web UI, a media server's settings, a dashboard), kept in a table of that software (`howto.toml`), held to the software's releases as one integration (`callboard tool guides`): each newest release one its instructions were checked against, each dashboard checked again in time; what's found kept beside the table for the project's own tests |
| `callboard/standard.py` | My standard: your minimum config (standard.toml, in your home folder), laid over each project's rules, the stricter of each; its check (`callboard tool standard`, rules `short` and `missing`) says where a project of yours hasn't got an integration it asks for. An integration like any other: on the board only where a file puts it. |
| `callboard/ui/` | The UI's copies from Dionysus: the theme kit (`theme/`) and the identicon. `refresh.py <Plex Cache checkout>` takes them again. |
| `tests/test_callboard.py` | callboard's own tests: the board, the rules, the gates, the check tools' shared code, Coverage and the UI, each in a project of its own in a temp folder (`python3 -m unittest discover -s tests`, or `callboard tool unittests`: callboard.toml's Unit Tests). |
| `dev/browsernews.py`, `browsernews.json` | Web Platform Updates, callboard's own check (on its own board alone: `[integrations.browsernews]` in its `callboard.toml`, never the library's, so no other project has it): what's new since the snapshot (`browsernews.json`) in MDN's browser data (every HTTP header and its parts, new or newly deprecated), in what Chromium itself knows of Permissions-Policy (asked of the page checks' Playwright: `document.featurePolicy.features()`) and in OWASP's Secure Headers lists, each item said once as a notice, with its support and MDN page, until `[browsernews.answers]` answers it (`"Permissions-Policy.camera" = true` where it's adopted, or why it's left out). `python3 dev/browsernews.py --snapshot` moves the snapshot on once every item is answered. |
| `callboard.toml`, `pyrightconfig.json`, `ruff.toml` | callboard checked by callboard: `callboard gate push` in this checkout. |

## What a project still brings

Its tests (any command), and the tools that are about the project itself. Plex Cache's are in its `dev/`: the
dependency check, the future tests, the translations, the style guide, the release checks and the security audits, each
built on `callboard/checks.py` and `policy.py`, and its tests of those tools on callboard.

A check of the project's own (an integration whose command runs a script of its own: `cmd = "python3 dev/mine.py"`)
holds settings of its own in its integration's table, as a project's `tests/run.py` holds its `SCHEMA`: the script
declares them, `SETTINGS = {"answers": policy.Setting("table", "…")}`, read from its text (never run) by
`callboard/policy.py` (`own_settings`). Only that integration has them. A `table` setting is a table of its own
(`[<id>.answers]`), each key `true` or the words that say why.

## On GitHub

A workflow fetches callboard beside the code, then runs the same commands:

```yaml
- run: |
    git clone --quiet --depth 1 --branch main https://github.com/drsassafras/Callboard "$RUNNER_TEMP/callboard"
    echo "CALLBOARD_HOME=$RUNNER_TEMP/callboard" >> "$GITHUB_ENV"
    echo "$RUNNER_TEMP/callboard/bin" >> "$GITHUB_PATH"
- run: callboard gate push --ci
```

## Licence

See `LICENSE`.
