// What every script of callboard's that node runs does the same on its command line (callboard/cli.py, for node), so
// each answers as a command line is expected to (GNU's options, POSIX's exit codes: the Command line checks hold them,
// tests/callboard_clichecks):
//
//     -h, --help      the script's usage, on stdout: exit 0
//     --version       the script's name and callboard's version, on stdout: exit 0
//     an option it doesn't have: said on stderr, nothing on stdout, exit 2
//
// A script calls front first, with its own command line, before it loads anything that might not be installed, and
// goes on when it comes back.
"use strict";
const fs = require("fs"), path = require("path");

const MISUSE = 2;

// callboard's version (bin/callboard's CALLBOARD_VERSION), read.
function version() {
  try {
    const m = /^CALLBOARD_VERSION="([^"]+)"/m.exec(fs.readFileSync(path.join(__dirname, "..", "bin", "callboard"), "utf-8"));
    return m ? m[1] : "unknown";
  } catch {
    return "unknown";
  }
}

/** @param {string} prog @param {string} about @param {string[]} lines */
function usage(prog, about, lines) {
  const width = Math.max(prog.length + 14, 20);
  return [about, "", ...lines.map((l) => "  " + l),
    "  " + (prog + " -h, --help").padEnd(width) + "   # this help",
    "  " + (prog + " --version").padEnd(width) + "   # the version"].join("\n");
}

// Help and the version answered and an option the script doesn't have refused (the process ends: 0 or 2); it comes back
// where it's the script's to go on with. args: the script's command line; options: the options it takes.
/** @param {string[]} args @param {string} prog @param {string} about @param {string[]} lines @param {string[]} [options] */
function front(args, prog, about, lines, options) {
  const name = prog.split(" ").pop();
  const end = (/** @type {number} */ code, /** @type {string} */ text) => { fs.writeSync(code ? 2 : 1, text + "\n"); process.exit(code); };
  if (args.includes("-h") || args.includes("--help")) end(0, usage(prog, about, lines));
  if (args.includes("--version")) end(0, "callboard " + name + " " + version());
  for (const a of args) {
    if (a.startsWith("-") && a !== "-" && !(options || []).includes(a)) end(MISUSE, `${name}: unknown option: ${a} (see ${prog} --help)`);
  }
}

// The script's argument at i in its command line (args), one it can't go on without: there, or said as misuse (exit 2)
/** @param {string[]} args @param {number} i @param {string} prog @param {string} what @returns {string} */
function needed(args, i, prog, what) {
  const v = args[i];
  if (v === undefined || v === "") { fs.writeSync(2, `${prog.split(" ").pop()}: ${what} is needed (see ${prog} --help)\n`); process.exit(MISUSE); }
  return v;
}

// A package of the tools' folder (req: a require from it) as the script uses it — Packages[name] in dev/web.d.ts, by
// the name it's loaded by: its own types aren't fetched with TypeScript
/** @template {keyof Packages} K @param {NodeJS.Require} req @param {K} name @returns {Packages[K]} */
function loaded(req, name) {
  return /** @type {Packages[K]} */ (required(req, name));
}

// A module loaded where it's found (req: a require from there), what it holds unknown until the script says
/** @param {NodeJS.Require} req @param {string} name @returns {unknown} */
function required(req, name) {
  /** @type {unknown} */
  const got = req(name);
  return got;
}

// A JSON file, read: what's in it unknown until the script says what it holds
/** @param {string} file @returns {unknown} */
function readJson(file) {
  /** @type {unknown} */
  const got = JSON.parse(fs.readFileSync(file, "utf8"));
  return got;
}

module.exports = { front, usage, version, needed, loaded, required, readJson, MISUSE };
