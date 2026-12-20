#!/usr/bin/env node
// DHTML's checks, the part of them Node runs (callboard/webcheck.py runs this, one tool a run, and says what it found
// through callboard/checks.py like every other check tool):
//
//     node webcheck.js <stylelint|eslint|typescript|htmlvalidate|axe|pages> <job.json>
//
// The job (a JSON file callboard/webcheck.py writes): "packages" (the folder whose node_modules has the tool: the
// project's own, or the one callboard fetched at its pin), "files" (each {"path", "as"}: the file, and what it's called
// in a finding; "made": true for one the project's plan made, which has no line of the project's to name), "targets"
// (the browsers, a Browserslist query), "graceful" (what a target lacks but the pages can do without: {feature: why}; a CSS feature by its caniuse name, a
// page's by its MDN path (html.…), a script's as js.<what the script asks for>),
// "settings" (the tool's own, from the project's package.json), "inline" (ESLint reads each page's own script too),
// "drawn" (html-validate reads each of the "a11y" pages as Chromium draws it too, by the Playwright in "drawer"),
// "standards" (the rules the standards that are on lay over ESLint's and Stylelint's own: {"eslint": {"rules",
// "plugins"}, "stylelint": {"rules"}}), "beside" (callboard's own install of the tool, for what it lays over the project's
// own: ESLint's presets and plugins), "eslint_own" (the project's own ESLint flat config and every script it may
// target: {"config", "files"}), and for TypeScript "tsconfig", for axe-core "a11y".
// What it prints: one JSON object, {"version", "findings": [{"path", "line", "col", "severity", "message", "code"}]}
// or {"error": why it couldn't run}. Nothing here decides what a finding is held as: callboard.toml's rules do.
//
// Stylelint reads the CSS twice: as written (the project's "stylelint" settings, else its recommended checks, and the
// rules of the standards that are on: css_colour_variables) and as the
// oldest targets get it (stylelint-no-unsupported-browser-features, caniuse's data, on what postcss-preset-env makes
// for them: a newer feature it rewrites for them is one the CSS can use). ESLint reads the scripts (its recommended
// checks; no feature a target lacks: eslint-plugin-compat), and with "inline" the script in each page's <script> tags,
// said at the page's own lines. html-validate reads the pages (its standard checks; no
// element, attribute or input type a target lacks: MDN's data), and with "drawn" each page as the browser drew it. TypeScript checks the scripts the project's jsconfig or
// tsconfig names. axe-core (its standard rules, none turned off) reads each page drawn in Chromium by Playwright, and
// the page checks (pages) use each page as a person would, there too.
"use strict";

const cli = require("./cli.js");
cli.front(process.argv.slice(2), "node callboard/webcheck.js", "DHTML's checks, the part of them Node runs (callboard/webcheck.py runs this, one tool a run).",
  ["node callboard/webcheck.js <tool> <job.json>     # the tool one of stylelint, eslint, typescript, htmlvalidate, axe, pages: its findings, as JSON on stdout"]);
const fs = require("fs");
const path = require("path");
const { createRequire } = require("module");

const [TOOL, JOB_FILE] = process.argv.slice(2);
// (the job: JSON from callboard/webcheck.py, each field as the header above says)
/** @typedef {{ path: string, as: string, made?: boolean }} JobFile */
/** @typedef {{ path: string, line: number, col: number, severity: string, message: string, code: string }} Finding */
/** @typedef {{ cmd: string[], env?: Record<string, string>, ready?: string }} ServerSpec */
/** @typedef {{ url?: string, server?: string, path?: string, label?: string, scheme?: string, storage?: Record<string, string> }} PageJob */
/** @typedef {{ servers?: Record<string, ServerSpec>, pages?: PageJob[], wait_for?: string, settle?: number, draw_wait?: number }} DrawPlan */
/** @typedef {{ extends?: string | string[], rules?: Record<string, unknown>, ignoreFiles?: string | string[] } & Record<string, unknown>} StylelintSettings */
/** @typedef {{ extends?: string[], ecmaVersion?: string | number, sourceType?: string, globals?: Record<string, boolean | string>, rules?: Record<string, unknown>, reportUnusedDisableDirectives?: boolean }} EslintSettings */
/**
 * @typedef {{ packages: string, typed?: string, root: string, files?: JobFile[], targets: string[], layers?: string[][],
 *   graceful?: Record<string, string>, settings: { stylelint?: StylelintSettings, eslint?: EslintSettings, htmlvalidate?: Record<string, unknown> },
 *   beside?: string, inline?: boolean, drawn?: boolean, drawer?: string, a11y?: DrawPlan, nocompat?: boolean, tsconfig?: string, eslint_own?: { config: string, files: JobFile[] } | null,
 *   standards?: { eslint?: { rules?: Record<string, unknown>, plugins?: Record<string, string>, typed?: boolean }, stylelint?: { rules?: Record<string, unknown> } },
 *   flags?: Record<string, string[]>, axe?: { standard?: string, skip?: string[], opened?: boolean }, chromium?: string, workers?: number,
 *   template?: string, skip?: unknown, capture?: string, drawn_from?: string }} Job
 */
// (the page checks' template, as this runs it: callboard/templates/pagechecks/pagechecks.js, or the person's own copy)
/**
 * @typedef {{ run(plan: DrawPlan, opts: Record<string, unknown>): Promise<{ error?: string, pages?: number, findings?: { severity: string, message: string, code: string }[] }>,
 *   startServer(name: string, spec: ServerSpec, root: string): Promise<{ url: string, stop(): void }>, inPage(leave?: string[]): void }} PageChecks
 */
/** @type {Job} */
let JOB = { packages: "", root: "", targets: [], settings: {} };
let from = require;
// The packages that read the scripts' types (typescript-eslint's parser and plugin): from their own folder at their pin
// (``typed``: tools.toml's [tseslint]), with the TypeScript they read, whatever ESLint runs — a project's own install
// may keep a TypeScript they can't (TypeScript 7 has no API of the kind they call).
const TYPED = ["@typescript-eslint/parser", "@typescript-eslint/eslint-plugin"];
let typedFrom = require;

// (a package of the tools' folder, as the script uses it: dev/web.d.ts Packages. needAny: one it doesn't name — a
// plugin a standard names — what it holds unknown)
/** @param {string} name @returns {unknown} */
function needAny(name) {
  const typed = TYPED.includes(name);
  const missing = (/** @type {unknown} */ e) => e instanceof Error && "code" in e && e.code === "MODULE_NOT_FOUND";
  try {
    return cli.required(typed ? typedFrom : from, name);
  } catch (e) {
    if (!missing(e)) throw e;
    if (!typed && JOB.beside) {   // (what callboard lays over the project's own install: from callboard's, at its pin)
      try {
        return cli.required(createRequire(path.join(JOB.beside, "x.js")), name);
      } catch (e2) {
        if (!missing(e2)) throw e2;
      }
    }
    throw new Error(`${name} isn't installed in ${typed ? JOB.typed || JOB.packages : JOB.packages}`, { cause: e });
  }
}
/** @template {keyof Packages} K @param {K} name @returns {Packages[K]} */
function need(name) {
  return /** @type {Packages[K]} */ (needAny(name));
}

/** @param {string} name */
function versionOf(name) {
  try {
    const pkg = /** @type {{ version?: unknown }} */ (cli.readJson(from.resolve(`${name}/package.json`)));
    return String(pkg.version || "");
  } catch {
    return "";
  }
}

/** @type {Record<string, string>} */
const SEVERITY = { 2: "error", 1: "warning", error: "error", warning: "warning" };

// A finding, told by the name its file was given: a made file (the project's plan drew it: a page as the app draws it)
// has no line of the project's, so where it is goes in the message.
/** @param {JobFile | null | undefined} file @param {number | string} line @param {number | string} col @param {string} severity @param {string} message @param {string} [code] @returns {Finding} */
function finding(file, line, col, severity, message, code) {
  const at = `${line || 0}:${col || 0}`;
  if (file && file.made) return { path: "", line: 0, col: 0, severity, message: `${file.as}:${at}: ${message}`, code: code || "" };
  return { path: file ? file.as : "", line: Number(line) || 0, col: Number(col) || 0, severity, message, code: code || "" };
}

// How far a tool has got, as it goes: on stderr, one record a line (the record separator, then JSON), which
// callboard/checks.py's json_out reads while it runs and moves DHTML's bar by — {"seen": a file it's done with} or
// {"part": [done, of]} of its own steps. Its findings stay one JSON object on stdout, at the end.
const FEED = "\x1e";
/** @param {JobFile | undefined} file */
function seen(file) { if (file && !file.made) process.stderr.write(FEED + JSON.stringify({ seen: file.as }) + "\n"); }
/** @param {number} done @param {number} of */
function part(done, of) { if (of > 0) process.stderr.write(FEED + JSON.stringify({ part: [done, of] }) + "\n"); }

const filesOf = (/** @type {string[]} */ ...exts) => (JOB.files || []).filter((f) => exts.includes(path.extname(f.path)));
const byPath = (/** @type {JobFile[]} */ files) => new Map(files.map((f) => [fs.existsSync(f.path) ? fs.realpathSync(f.path) : f.path, f]));

// ---------------------------------------------------------------- Stylelint
// What postcss-preset-env makes of the CSS for the oldest targets (the newer forms left out), with a map back to the
// lines it was written on: what the check of the targets looks at.
/** @param {string} file */
async function forTargets(file) {
  const preset = need("postcss-preset-env")({ browsers: JOB.targets, autoprefixer: false, preserve: false });
  const result = await need("postcss")([preset]).process(fs.readFileSync(file, "utf8"),
    { from: file, map: { inline: false, annotation: false, sourcesContent: false } });
  const postcssDir = path.dirname(from.resolve("postcss/package.json"));
  const { SourceMapConsumer } = cli.loaded(createRequire(path.join(postcssDir, "x.js")), "source-map-js");   // (postcss's own)
  const map = new SourceMapConsumer(result.map.toJSON());
  return { css: result.css, at: (/** @type {number} */ line, /** @type {number} */ column) => map.originalPositionFor({ line, column: Math.max(0, column - 1) }) };
}

async function stylelint() {
  const lint = need("stylelint");
  const files = filesOf(".css");
  /** @type {Finding[]} */
  const found = [];
  // (the project's settings; where they name neither a set to start from nor rules of their own, its recommended checks)
  const said = JOB.settings.stylelint || {};
  const config = said.extends || said.rules ? { ...said } : { ...said, extends: ["stylelint-config-recommended"] };
  // (the rules the standards that are on add: under the project's own, which hold as it set them)
  const std = (JOB.standards || {}).stylelint || {};
  config.rules = { ...(std.rules || {}), ...(said.rules || {}) };
  // (its globs of files to skip are the project's, read from the project's folder: Stylelint would read them from where
  // its settings are based, the packages' folder)
  const root = JOB.root && fs.existsSync(JOB.root) ? fs.realpathSync(JOB.root) : "";
  if (config.ignoreFiles && root) config.ignoreFiles = /** @type {string[]} */ ([]).concat(config.ignoreFiles).map((g) => (path.isAbsolute(g) ? g : path.posix.join(root.split(path.sep).join("/"), g)));
  // as written. Each file by its real path, told by the name it was given: Stylelint's glob finds nothing at a path
  // that goes through a symlink inside a symlinked folder (a Mac's /tmp is /private/tmp)
  const given = byPath(files);
  if (files.length) {
    const { results } = await lint.lint({ files: [...given.keys()], config, configBasedir: JOB.packages });
    for (const r of results) {
      for (const w of r.warnings) found.push(finding(given.get(r.source), w.line, w.column, SEVERITY[w.severity] || "error", w.text.replace(/\s*\([\w/-]+\)$/, ""), w.rule));
      for (const w of r.invalidOptionWarnings || []) found.push(finding(null, 0, 0, "error", `stylelint settings: ${w.text}`, "settings"));
    }
    part(1, JOB.nocompat ? 1 : 2);   // (as written: its first pass, every file at once)
  }
  // as the targets get it: no CSS feature a target lacks (partly: what's there is what the pages use), but the ones the
  // pages can do without; found, it's told by the line it was written on
  const graceful = Object.keys(JOB.graceful || {}).filter((id) => !id.includes("."));
  const compat = { plugins: ["stylelint-no-unsupported-browser-features"],
    rules: { "plugin/no-unsupported-browser-features": [true, { ignorePartialSupport: true, ignore: graceful }] } };
  let looked = 0;
  for (const file of JOB.nocompat ? [] : files) {   // (nocompat: every layer that speaks of browsers says not to check)
    looked++;
    const built = await forTargets(file.path);
    const got = await lint.lint({ code: built.css, codeFilename: file.path, config: compat, configBasedir: JOB.packages });
    for (const r of got.results) {
      for (const w of r.warnings) {
        const at = built.at(w.line, w.column);
        const text = w.text.replace(/\s*\([\w/-]+\)$/, "");
        found.push(at.line ? finding(file, at.line, (at.column || 0) + 1, "error", text, w.rule)
          : finding(file, 0, 0, "error", `${text} (as the targets get it, line ${w.line})`, w.rule));
      }
    }
    seen(file);   // (both its passes done)
    part(files.length + looked, 2 * files.length);
  }
  return { version: versionOf("stylelint"), findings: found };
}

// ---------------------------------------------------------------- ESLint
// The scripts' checks: the settings' "extends" (ESLint's recommended checks, eslint-plugin-compat's), then their own
// language settings and rules. A script Node runs (``node``: the patterns of those, by their #! line, and the modules
// they load from the project) is read as Node reads it, a CommonJS module with Node's globals; the rest as a page's,
// with the browser's.
/** @param {string[]} [node] @param {{ cwd: string, linted: string[], pages?: Map<string, string> }} [typed] */
function eslintConfig(node = [], typed = { cwd: "", linted: [] }) {
  const own = { extends: ["@eslint/js:recommended", "eslint-plugin-compat:flat/recommended"], ecmaVersion: "latest", sourceType: "script", ...(JOB.settings.eslint || {}) };
  if (JOB.nocompat) own.extends = own.extends.filter((/** @type {string} */ name) => !name.startsWith("eslint-plugin-compat"));
  /** @type {Record<string, () => unknown>} */
  const presets = { "@eslint/js:recommended": () => need("@eslint/js").configs.recommended,
    "eslint-plugin-compat:flat/recommended": () => need("eslint-plugin-compat").configs["flat/recommended"] };
  const globals = need("globals");
  const std = (JOB.standards || {}).eslint || {};   // (the standards' rules, and the plugins they're from: under the project's own)
  const plugins = Object.fromEntries(Object.entries(/** @type {Record<string, string>} */ (std.plugins || {})).map(([prefix, pkg]) => [prefix, needAny(pkg)]));
  // (what a target lacks but the scripts can do without, as "graceful" names it: js.<what the script asks for>, the
  // name eslint-plugin-compat finds it by. The script asks whether it's there first: that's what makes it one)
  const graceful = Object.keys(JOB.graceful || {}).filter((id) => id.startsWith("js.")).map((id) => id.slice(3));
  return [
    ...own.extends.map((/** @type {string} */ name) => {
      const preset = presets[name];
      if (!preset) throw new Error(`eslint settings: no such preset: ${name} (${Object.keys(presets).join(", ")})`);
      return preset();
    }),
    { languageOptions: { ecmaVersion: own.ecmaVersion, sourceType: own.sourceType },
      ...(own.reportUnusedDisableDirectives === undefined ? {} : { linterOptions: { reportUnusedDisableDirectives: own.reportUnusedDisableDirectives ? "error" : "off" } }),
      settings: { browserslistOpts: { path: JOB.packages }, lintAllEsApis: true, polyfills: graceful }, plugins, rules: { ...(std.rules || {}), ...(own.rules || {}) } },
    { ...(node.length ? { ignores: node } : {}), languageOptions: { globals: { ...globals.browser, ...(own.globals || {}) } } },
    ...(node.length ? [{ files: node, languageOptions: { sourceType: "commonjs", globals: { ...globals.node, ...(own.globals || {}) } } }] : []),
    ...(std.typed ? [...typedParsing(typed.cwd, typed.linted, typed.pages || /** @type {Map<string, string>} */ (new Map())),   // (a script Node runs: its top level a function's, as Node runs it)
      ...(node.length ? [{ files: node, languageOptions: { parserOptions: { ecmaFeatures: { globalReturn: true } } } }] : [])] : []),
  ];
}

// A rule that reads the scripts' types (a standard's ``eslint_typed``: js_promises, js_no_any) has typescript-eslint's
// parser read them as the TypeScript check does (the TypeScript pinned beside it, the version typescript-eslint reads):
// one program of the project's jsconfig.json or tsconfig.json as it is, with every other file linted laid beside the
// scripts it names (``linted``: a script it doesn't name, a page's own script by its name — ``pages``, their code, read
// from the page, no file of their own), so each is read with the globals and types the project declares (its web.d.ts),
// and Node's own types where the config names them (@types/node, pinned beside it: "types": ["node"]). Each file by its
// pattern under ESLint's folder (``cwd``).
/** @type {unknown} */
let typedProgram = null;
/** @param {string} cwd @param {string[]} linted @param {Map<string, string>} pages @returns {object[]} */
function typedParsing(cwd, linted, pages) {
  if (!JOB.tsconfig) throw new Error("a standard that reads the scripts' types (js_promises, js_no_any) needs the project's jsconfig.json or tsconfig.json");
  if (!linted.length) return [];
  if (!typedProgram) {
    const ts = cli.loaded(typedFrom, "typescript"), config = path.resolve(JOB.tsconfig);
    const parsed = ts.parseJsonConfigFileContent(ts.readConfigFile(config, ts.sys.readFile).config, ts.sys, path.dirname(config));
    /** @type {string[]} */
    let typeRoots = [];
    try { typeRoots = [path.dirname(path.dirname(typedFrom.resolve("@types/node/package.json")))]; } catch { /* (not fetched with it) */ }
    const options = { ...parsed.options, ...(typeRoots.length ? { typeRoots } : {}) };
    const host = ts.createCompilerHost(options, true);
    const { getSourceFile, fileExists, readFile } = host;
    host.getSourceFile = (/** @type {string} */ f, /** @type {unknown} */ how, /** @type {unknown[]} */ ...rest) => {
      const code = pages.get(path.resolve(f));
      return code === undefined ? getSourceFile.call(host, f, how, ...rest) : ts.createSourceFile(f, code, how, true);
    };
    host.fileExists = (/** @type {string} */ f) => pages.has(path.resolve(f)) || fileExists.call(host, f);
    host.readFile = (/** @type {string} */ f) => pages.get(path.resolve(f)) ?? readFile.call(host, f);
    typedProgram = ts.createProgram({ rootNames: [...new Set([...parsed.fileNames.map((f) => path.resolve(f)), ...linted])], options, host });
  }
  const parser = need("@typescript-eslint/parser");
  return [{ files: linted.map((f) => asPattern(cwd, f)), languageOptions: { parser, parserOptions: { programs: [typedProgram] } } }];
}

// A script Node runs: its first line is a #! that names node ("#!/usr/bin/env node"), or it's a module one of those
// loads from the project (require("./cli.js")), or one that module loads in turn
const NODE_SCRIPT = /^#!\S*(?:\/env(?:\s+-\S+)*\s+|\/)node(?:\s|$)/;
/** @param {string} file */
function forNode(file) {
  try {
    return NODE_SCRIPT.test(fs.readFileSync(file, "utf8").split("\n", 1)[0] || "");
  } catch {
    return false;
  }
}

const REQUIRED = /\brequire\(\s*["'](\.{1,2}\/[^"']+)["']\s*\)/g;
/** @param {string[]} paths @returns {string[]} */
function forNodeAll(paths) {
  const named = new Set(paths.map((p) => path.resolve(p)));
  const node = new Set([...named].filter(forNode));
  const todo = [...node];
  while (todo.length) {
    const file = /** @type {string} */ (todo.pop());   // (todo isn't empty)
    let text;
    try {
      text = fs.readFileSync(file, "utf8");
    } catch {
      continue;
    }
    for (const m of text.matchAll(REQUIRED)) {
      const base = path.resolve(path.dirname(file), m[1] || "");
      const hit = [base, base + ".js", base + ".cjs"].find((f) => named.has(f));
      if (hit && !node.has(hit)) {
        node.add(hit);
        todo.push(hit);
      }
    }
  }
  return paths.filter((p) => node.has(path.resolve(p)));
}

// A file's own path as a pattern of ESLint's (from ``cwd``, its glob characters taken as they are)
const asPattern = (/** @type {string} */ cwd, /** @type {string} */ file) => path.relative(cwd, file).split(path.sep).join("/").replace(/[\\*?[\]{}()!+@]/g, "\\$&");

// The folder that holds every file named (ESLint passes over a file outside its own folder)
/** @param {string[]} files */
function common(files) {
  let dir = path.resolve(JOB.root);
  for (const f of files) {
    while (path.relative(dir, path.resolve(f)).startsWith("..")) dir = path.dirname(dir);
  }
  return dir;
}

// A page's own scripts: each <script> with no src whose type is a script's (none, a JavaScript MIME type, or module),
// as {code, module}, the code laid where it stands in the page — the lines before it blank, its first line's start
// spaced — so what ESLint says of it is at the page's own line and column.
const SCRIPT_TAG = /<script\b([^>]*)>([\s\S]*?)<\/script\s*>/gi;
const SCRIPT_TYPES = new Set(["", "module", "text/javascript", "application/javascript", "text/ecmascript", "application/ecmascript"]);
/** @param {string} html */
function pageScripts(html) {
  /** @type {{ code: string, module: boolean }[]} */
  const out = [];
  for (const m of html.matchAll(SCRIPT_TAG)) {
    const attrs = m[1] || "";
    if (/\bsrc\s*=/i.test(attrs)) continue;
    const type = ((/\btype\s*=\s*["']?([^"'\s>]*)/i.exec(attrs) || [])[1] || "").toLowerCase();
    if (!SCRIPT_TYPES.has(type)) continue;   // (JSON, a template, an import map: not a script)
    const start = m.index + m[0].indexOf(">") + 1;   // (where its code starts: just after the opening tag)
    const before = html.slice(0, start), line = before.split("\n").length - 1, col = start - (before.lastIndexOf("\n") + 1);
    out.push({ code: "\n".repeat(line) + " ".repeat(col) + (m[2] || ""), module: type === "module" });
  }
  return out;
}

// The project's own flat config (``eslint_own``: its eslint.config.*), as ``eslint .`` runs it, with callboard's on top:
// the standards that are on — each rule the project's config doesn't set for any file it lints, as over its package.json
// settings — the rules mine and my standard set, and, on the scripts beside the pages, no feature a target lacks.
// Each of the project's scripts its config targets is linted so; the scripts beside the pages it leaves out are still
// linted as in a project with none.
/** @param {Eslint} base @param {string[]} linted @param {string[]} web @param {string} cwd @returns {Promise<object[]>} */
async function ownLayer(base, linted, web, cwd) {
  const std = (JOB.standards || {}).eslint || {}, mine = JOB.settings.eslint || {};
  /** @type {Set<string>} */
  const theirs = new Set();
  for (const f of linted) Object.keys(((await base.calculateConfigForFile(f)) || {}).rules || {}).forEach((r) => theirs.add(r));
  const plugins = Object.fromEntries(Object.entries(/** @type {Record<string, string>} */ (std.plugins || {})).map(([prefix, pkg]) => [prefix, needAny(pkg)]));
  const graceful = Object.keys(JOB.graceful || {}).filter((id) => id.startsWith("js.")).map((id) => id.slice(3));
  const rules = { ...Object.fromEntries(Object.entries(std.rules || {}).filter(([r]) => !theirs.has(r))), ...(mine.rules || {}) };
  const onWeb = web.filter((f) => linted.includes(f)).map((f) => asPattern(cwd, f));
  return [
    ...(Object.keys(plugins).length || Object.keys(rules).length ? [{ plugins, rules }] : []),
    ...(!JOB.nocompat && onWeb.length ? [{ .../** @type {object} */ (need("eslint-plugin-compat").configs["flat/recommended"]), files: onWeb,
      settings: { browserslistOpts: { path: JOB.packages }, lintAllEsApis: true, polyfills: graceful } }] : []),
    ...(std.typed ? typedParsing(cwd, linted, /** @type {Map<string, string>} */ (new Map())) : []),
  ];
}

async function eslint() {
  const { ESLint } = need("eslint");
  const files = filesOf(".js", ".mjs", ".cjs");
  const pages = JOB.inline ? filesOf(".html", ".htm") : [];
  const ownJob = JOB.eslint_own || null;
  const ownGiven = byPath(ownJob ? ownJob.files : []);
  /** @type {Eslint | null} */
  let ownLinter = null;
  /** @type {Set<string>} */
  const ownLints = new Set();   // (the project's scripts its config targets: linted by it)
  if (ownJob) {
    const cwd = path.dirname(path.resolve(ownJob.config));
    const base = new ESLint({ cwd, overrideConfigFile: ownJob.config });
    for (const p of ownGiven.keys()) if (!await base.isPathIgnored(p)) ownLints.add(p);
    const web = [...byPath(files).keys()];
    ownLinter = new ESLint({ cwd, overrideConfigFile: ownJob.config, overrideConfig: await ownLayer(base, [...ownLints], web, cwd) });
  }
  const given = byPath([...files.filter((f) => !ownLints.has(fs.existsSync(f.path) ? fs.realpathSync(f.path) : f.path)), ...pages]);
  /** @type {Finding[]} */
  const found = [];
  for (const one of ownLints) {   // (the project's own config, with callboard's on top: each said as it's done)
    for (const r of await /** @type {Eslint} */ (ownLinter).lintFiles([one])) {
      for (const m of r.messages) found.push(finding(ownGiven.get(r.filePath), m.line, m.column, SEVERITY[m.severity] || "error", m.message, m.ruleId || ""));
    }
    seen(ownGiven.get(one));
  }
  if (given.size) {
    const paths = [...given.keys()];
    const scripts = paths.filter((p) => !/\.html?$/i.test(p));
    const cwd = common(paths);
    const node = forNodeAll(scripts).map((p) => asPattern(cwd, p));
    // (each file linted, a page's script by the name it's linted under: the page's own beside ".js", its second
    // beside ".1.js" and so on; ``pages``: each of those names' code)
    /** @type {Map<string, string>} */
    const pageCode = new Map();
    const named = (/** @type {string} */ page, /** @type {number} */ n) => path.resolve(cwd, page) + (n ? `.${n}.js` : ".js");
    for (const p of paths.filter((one) => /\.html?$/i.test(one))) pageScripts(fs.readFileSync(p, "utf8")).forEach((s, n) => pageCode.set(named(p, n), s.code));
    const own = [...scripts.map((p) => path.resolve(cwd, p)), ...pageCode.keys()];
    const typed = { cwd, linted: own, pages: pageCode };
    const linter = new ESLint({ cwd, overrideConfigFile: true, overrideConfig: eslintConfig(node, typed), errorOnUnmatchedPattern: true });
    /** @type {Eslint | null} */
    let modules = null;   // (a page's <script type="module">: read as a module, whatever the scripts' own settings say)
    for (const one of paths) {   // (a file at a time, the one linter: each said as it's done)
      const page = /\.html?$/i.test(one);
      /** @type {LintResult[]} */
      const results = [];
      if (!page) results.push(...await linter.lintFiles([one]));
      for (const [n, s] of (page ? pageScripts(fs.readFileSync(one, "utf8")) : []).entries()) {   // (each said as the page's: a name ESLint lints it under, as ``named``)
        if (s.module && !modules) modules = new ESLint({ cwd, overrideConfigFile: true, overrideConfig: [...eslintConfig([], typed), { languageOptions: { sourceType: "module" } }] });
        const by = s.module && modules ? modules : linter;
        results.push(...(await by.lintText(s.code, { filePath: named(one, n) })).map((r) => ({ ...r, filePath: one })));
      }
      for (const r of results) {
        for (const m of r.messages) found.push(finding(given.get(r.filePath), m.line, m.column, SEVERITY[m.severity] || "error", m.message, m.ruleId || ""));
      }
      seen(given.get(one));
    }
  }
  return { version: versionOf("eslint"), findings: found };
}

// ---------------------------------------------------------------- TypeScript
// Whether a TypeScript config (or one it extends) builds incrementally: "incremental" or "composite" on. TypeScript 7
// has no API to read it with, and takes --tsBuildInfoFile whatever the config says: there, always
/** @param {string} config @returns {boolean} */
function incremental(config) {
  if (Number(versionOf("typescript").split(".")[0]) >= 7) return true;
  try {
    const ts = cli.loaded(from, "typescript");
    const o = ts.parseJsonConfigFileContent(ts.readConfigFile(config, ts.sys.readFile).config, ts.sys, path.dirname(config)).options;
    return !!(o.incremental || o.composite);
  } catch {
    return false;
  }
}

// tsc on the project's jsconfig.json or tsconfig.json (checkJs: the scripts as they are, no build): what it finds in any
// of the scripts it names counts, since they share their globals. With "inline", each page's own scripts are checked
// with them, each on its own (a module of its own, so two pages' names never meet) and laid where it stands in the
// page, so what tsc says is at the page's line and column. Node's own types ride beside TypeScript (@types/node, pinned
// with it): a config that names them ("types": ["node"]) gets them.
function typescript() {
  const tsconfig = JOB.tsconfig;
  if (!tsconfig) return { error: "TypeScript's check needs the project's jsconfig.json or tsconfig.json" };
  const tsc = path.join(path.dirname(from.resolve("typescript/package.json")), "bin", "tsc");
  const base = path.dirname(tsconfig);
  /** @type {Map<string, string>} */
  const pages = new Map();
  /** @type {string[]} */
  const made = [];   // (a page's script, as tsc reads it -> the page; the scripts laid out)
  let config = tsconfig, scratch = "";
  for (const page of JOB.inline ? filesOf(".html", ".htm").map((f) => path.resolve(f.path)) : []) {
    pageScripts(fs.readFileSync(page, "utf8")).forEach((s, n) => {
      if (!scratch) scratch = fs.mkdtempSync(path.join(require("os").tmpdir(), "webcheck-ts-"));
      const file = path.join(scratch, `${pages.size}-${path.basename(page)}-${n}.mjs`);
      fs.writeFileSync(file, s.code + "\nexport {};\n");   // (after its last line: what's said of it keeps its place)
      made.push(file);
      pages.set(file, page).set(fs.realpathSync(file), page);   // (by either name tsc says it: the temp folder may be a link)
    });
  }
  if (scratch) {   // (the project's config, its scripts and settings as they are, with the pages' laid beside them)
    config = path.join(scratch, "tsconfig.json");
    fs.writeFileSync(config, JSON.stringify({ extends: path.resolve(tsconfig), files: made }));
  }
  /** @type {string[]} */
  let types = [];
  try { types = ["--typeRoots", path.dirname(path.dirname(from.resolve("@types/node/package.json")))]; } catch { /* (not fetched with it) */ }
  // (a config that builds incrementally keeps tsc's notes of its build in the project: --noEmit writes them too, so
  // this run's go to a folder of its own, gone after — the project's next build reads only its own)
  const notes = incremental(path.resolve(tsconfig)) ? fs.mkdtempSync(path.join(require("os").tmpdir(), "webcheck-tsinfo-")) : "";
  let got;
  try {
    got = require("child_process").spawnSync(process.execPath, [tsc, "-p", config, "--noEmit", "--pretty", "false", ...types,
      ...(notes ? ["--tsBuildInfoFile", path.join(notes, "tsbuildinfo")] : []), ...((JOB.flags || {}).typescript || [])], { encoding: "utf8", cwd: base });
  } finally {
    if (scratch) fs.rmSync(scratch, { recursive: true, force: true });
    if (notes) fs.rmSync(notes, { recursive: true, force: true });
  }
  if (got.error) throw got.error;
  const shown = (/** @type {string} */ p) => {
    const at = path.resolve(base, p), r = path.relative(JOB.root, pages.get(at) || at);
    return r && !r.startsWith("..") ? r.split(path.sep).join("/") : p;
  };
  /** @type {Finding[]} */
  const found = [];
  for (const line of (got.stdout + got.stderr).split("\n")) {
    const m = line.match(/^(.+?)\((\d+),(\d+)\): (error|warning) (TS\d+): (.*)$/);
    if (m) found.push({ path: shown(m[1] || ""), line: Number(m[2]), col: Number(m[3]), severity: m[4] || "error", message: m[6] || "", code: m[5] || "" });
    else if (line.trim() && !/^\s/.test(line)) found.push({ path: "", line: 0, col: 0, severity: "error", message: line.trim(), code: "" });  // (tsc couldn't run as asked)
    else if (line.trim() && found.length) /** @type {Finding} */ (found[found.length - 1]).message += " " + line.trim();   // (found has one)
  }
  if (got.status && !found.length) return { error: `tsc stopped (${got.status})` };
  return { version: versionOf("typescript"), findings: found };
}

// ---------------------------------------------------------------- html-validate
// The browsers of the targets as MDN's compatibility data names them (the rest, UC Browser and the like, it has no data for).
/** @type {Record<string, string>} */
const BCD_BROWSERS = { chrome: "chrome", edge: "edge", firefox: "firefox", safari: "safari", opera: "opera", ios_saf: "safari_ios",
  and_chr: "chrome_android", and_ff: "firefox_android", samsung: "samsunginternet_android", op_mob: "opera_android", android: "webview_android" };

// The oldest version of each target browser (MDN's names): what a feature has to be in, for the pages to use it.
/** @returns {Record<string, number>} */
function oldestTargets() {
  /** @type {Record<string, number>} */
  const oldest = {};
  for (const entry of need("browserslist")(JOB.targets)) {
    const [name = "", version = ""] = entry.split(" ");
    const bcd = BCD_BROWSERS[name];
    const v = parseFloat(version.split("-")[0] || "");
    if (bcd && !Number.isNaN(v) && !((oldest[bcd] ?? Infinity) <= v)) oldest[bcd] = v;
  }
  return oldest;
}

// Which of the targets lack a feature (an element, an attribute, an input type): from its MDN support statements, a
// version it's in (not behind a flag, not prefixed or under another name, not removed since) no newer than the oldest target.
/** @param {BcdCompat | undefined} compat @param {Record<string, number>} oldest @param {Bcd} bcd @returns {string[]} */
function lacking(compat, oldest, bcd) {
  if (!compat) return [];
  const has = (/** @type {BcdStatement | undefined} */ stmt, /** @type {number} */ v) => {
    if (!stmt || stmt.flags || stmt.prefix || stmt.alternative_name) return false;
    const added = stmt.version_added;
    if (added === true) return true;
    if (!added || added === "preview") return false;
    const removed = typeof stmt.version_removed === "string" ? parseFloat(stmt.version_removed.replace("≤", "")) : null;
    return parseFloat(added.replace("≤", "")) <= v && !(removed !== null && removed <= v);
  };
  return Object.entries(oldest).filter(([b, v]) => {
    const support = compat.support[b];
    if (support === undefined) return false;  // (no data for it)
    return !/** @type {BcdStatement[]} */ ([]).concat(support).some((stmt) => has(stmt, v));
  }).map(([b, v]) => `${(bcd.browsers[b] || { name: b }).name} ${v}`);
}

// A feature of MDN's data by its path (html.elements.input.type_date), or undefined where it has none
/** @param {BcdNode} bcd @param {string} id @returns {BcdNode | undefined} */
function bcdAt(bcd, id) {
  /** @type {BcdNode | undefined} */
  let o = bcd;
  for (const k of id.split(".")) {
    const next = o[k];
    if (!next || typeof next !== "object") return undefined;
    o = /** @type {BcdNode} */ (next);
  }
  return o;
}

// html-validate's check of the pages against the targets: each element, attribute and input type in a version of every
// one (MDN's data; the CSS's and scripts' checks are Stylelint's and eslint-plugin-compat's, on the same list).
function compatPlugin() {
  const { Rule } = need("html-validate");
  const bcd = need("@mdn/browser-compat-data");
  const oldest = oldestTargets();
  const graceful = JOB.graceful || {};
  class Compat extends Rule {
    setup() {
      // a feature: its MDN path (as "graceful" names it) and data
      const at = (/** @type {string} */ id) => /** @type {[string, BcdNode | undefined]} */ ([id, bcdAt(bcd, id)]);
      /** @param {unknown} node @param {string} what @param {[string, BcdNode | undefined]} feature @param {unknown} [location] */
      const check = (node, what, [id, data], location) => {
        if (!data || graceful[id]) return;
        const missing = lacking(data.__compat, oldest, bcd);
        if (missing.length) this.report(node, `${what} isn't in ${missing.join(", ")} (${id})`, location);
      };
      this.on("tag:start", (event) => {
        const el = event.target, name = el && el.tagName;
        if (!el || !name) return;
        const tag = name.toLowerCase();
        check(el, `<${tag}>`, at(bcd.html.elements[tag] ? `html.elements.${tag}` : `svg.elements.${tag}`));
      });
      this.on("attr", (event) => {
        const el = event.target, key = String(event.key || "").toLowerCase();
        const tag = el && el.tagName ? el.tagName.toLowerCase() : "";
        const html = bcd.html.elements[tag];
        if (!html || key.includes(".")) return;  // (an SVG's attributes: drawn as the element is)
        let id = html[key] ? `html.elements.${tag}.${key}` : `html.global_attributes.${key}`;
        const type = tag === "input" && key === "type" && event.value ? `type_${String(event.value).toLowerCase()}` : "";
        if (type && html[type]) id = `html.elements.input.${type}`;
        check(el, `${tag}[${key}${type ? `=${String(event.value)}` : ""}]`, at(id), event.keyLocation);
      });
    }
  }
  return { name: "web-compat", rules: { "web-compat/compat": Compat } };
}

async function htmlvalidate() {
  const { HtmlValidate } = need("html-validate");
  const own = { extends: ["html-validate:standard"], rules: {}, ...(JOB.settings.htmlvalidate || {}) };
  const config = { ...own, plugins: [compatPlugin()], rules: { ...own.rules, "web-compat/compat": JOB.nocompat ? "off" : "error" } };
  const hv = new HtmlValidate(config);
  /** @type {Finding[]} */
  const found = [];
  for (const file of filesOf(".html", ".htm")) {
    const report = await hv.validateFile(file.path);
    for (const r of report.results) {
      for (const m of r.messages) found.push(finding(file, m.line, m.column, SEVERITY[m.severity] || "error", m.message, m.ruleId || ""));
    }
    seen(file);
  }
  if (JOB.drawn && ((JOB.a11y || {}).pages || []).length) {
    const got = await asDrawn(new HtmlValidate({ ...config, rules: { ...config.rules, ...Object.fromEntries(AS_WRITTEN.map((r) => [r, "off"])) } }));
    if (got.findings === undefined) return { version: versionOf("html-validate"), error: got.error };
    found.push(...got.findings);
  }
  return { version: versionOf("html-validate"), findings: found };
}

// A page's document as the browser has it now (its doctype, then the whole of it): what html-validate reads as drawn.
/** @param {Pw.Page} p @returns {Promise<string>} */
const drawnHtml = (p) => p.evaluate(() => { const d = globalThis.document; return (d.doctype ? `<!DOCTYPE ${d.doctype.name}>\n` : "") + d.documentElement.outerHTML; });

// The pages axe-core's pass drew and kept for html-validate ("capture": {"pages": [[label, html]], in the plan's order}
// or {"error"}), each read by ``read``; a capture that isn't there, or doesn't hold every page, is said as an error.
/** @param {string} file @param {(html: string, label: string) => Promise<void>} read @returns {Promise<{ pages: number, error?: undefined } | { error: string, pages?: undefined }>} */
async function fromCapture(file, read) {
  /** @type {{ pages?: [string, string][], error?: string }} */
  let kept;
  try {
    kept = /** @type {{ pages?: [string, string][], error?: string }} */ (cli.readJson(file));
  } catch {
    return { error: "the pages as drawn weren't kept by the accessibility check's pass" };
  }
  if (kept.error) return { error: kept.error };
  const pages = kept.pages || [];
  const want = ((JOB.a11y || {}).pages || []).length;
  if (pages.length !== want) return { error: `the accessibility check's pass kept ${pages.length} of ${want} pages as drawn` };
  for (const [label, html] of pages) await read(html, label);
  return { pages: pages.length };
}

// What a drawn page can't say, as the browser writes its document out (the same for every page, whatever its source
// says): how it was written — the doctype's case, a boolean attribute's ="" or an empty one's, quotes, case, a void
// element's slash, spacing — and a style a script set (element.style: the page's CSS through the CSSOM, which its
// Content-Security-Policy allows, written out as a style="…"). Its file is read as written, with all of them.
const AS_WRITTEN = ["doctype-style", "attribute-boolean-style", "attribute-empty-style", "attr-quotes", "attr-case", "element-case", "void-style",
  "no-trailing-whitespace", "attr-delimiter", "no-inline-style"];

// Each of the job's "a11y" pages as Chromium draws it (drawEach: as axe-core reads them), its script run and what it
// paints painted, read by html-validate as the browser has the document then — the HTML a page's script makes, which no
// file holds. A finding is the rule, the element (its selector: the drawn page's lines are the browser's, not the
// project's) and the pages it's on, as axe-core's are.
/** @param {HtmlValidator} hv @returns {Promise<{ findings: Finding[], error?: undefined } | { error: string, findings?: undefined }>} */
async function asDrawn(hv) {
  /** @type {Map<string, { m: LintMessage, where: string[] }>} */
  const found = new Map();   // rule + element + message -> { m, where: [] }
  const read = async (/** @type {string} */ html, /** @type {string} */ label) => {
    const report = await hv.validateString(html, label);
    for (const r of report.results) for (const m of r.messages) {
      const key = `${m.ruleId}\t${m.selector || ""}\t${m.message}`;
      let one = found.get(key);
      if (!one) found.set(key, one = { m, where: [] });
      one.where.push(label);
    }
  };
  // (the pages as axe-core's pass of the same run drew them, where it did — "drawn_from": each page drawn once for
  // both; that pass's own error is this one's, never a page passed over — else drawn here)
  const got = JOB.drawn_from ? await fromCapture(JOB.drawn_from, read) : await drawEach(JOB.a11y || {}, async (p, label) => read(await drawnHtml(p), label));
  if (got.error) return { error: got.error };
  const list = [...found.values()].sort((a, b) => String(a.m.ruleId).localeCompare(String(b.m.ruleId)) || String(a.m.selector).localeCompare(String(b.m.selector)));
  return { findings: list.map(({ m, where }) => ({ path: "", line: 0, col: 0, severity: SEVERITY[m.severity] || "error",
    message: `${m.selector || "the page"}: ${m.message} (as drawn) on ${shownPages(where)}`, code: m.ruleId || "" })) };
}

// ---------------------------------------------------------------- axe-core
// The accessibility check (axe-core, its standard rules, none turned off) of each page of the job's "a11y", drawn in
// Chromium by Playwright: {"servers": {name: {"cmd": [...], "env": {...}, "ready": "/path"}}, "pages": [{"url" or
// "server" + "path", "label", "scheme": "light" | "dark", "storage": {key: value}}], "wait_for": a selector the page has
// once it's drawn, "settle": ms to wait after it}. A server's command is given the port as {port}. A finding is the
// rule, the element and the pages it's on (the same element on forty pages is one finding, not forty). A page that
// never shows its "wait_for" isn't checked: axe-core would only find a page not drawn yet (no heading, no landmarks),
// so the run says which pages didn't draw and that it didn't run — unchecked, never clean, never a page's findings.
/** @type {Record<string, string>} */
const IMPACT = { critical: "error", serious: "error", moderate: "warning", minor: "warning" };

// (the template's: one way to start a page's server, for the page checks and axe-core alike)
/** @param {string} [file] @returns {PageChecks} */
const pageChecks = (file) => /** @type {PageChecks} */ (cli.required(require, file || path.join(__dirname, "templates", "pagechecks", "pagechecks.js")));
const startServer = (/** @type {string} */ name, /** @type {ServerSpec} */ spec) => pageChecks().startServer(name, spec, JOB.root);

// axe-core's own options for a run, from the job's "axe" (callboard's layers: it has no settings file): the standard it
// tests against (runOnly, by tag: a level takes in the ones under it) and the rules left out (each enabled: false)
/** @type {Record<string, string[]>} */
const AXE_TAGS = { wcag2a: ["wcag2a", "wcag21a"], wcag2aa: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"], wcag22aa: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] };
function axeOptions() {
  const said = JOB.axe || {}, tags = said.standard ? AXE_TAGS[said.standard] : undefined;
  /** @type {{ runOnly?: { type: string, values: string[] }, rules?: Record<string, { enabled: boolean }> }} */
  const opts = {};
  if (tags) opts.runOnly = { type: "tag", values: tags };
  if (said.skip && said.skip.length) opts.rules = Object.fromEntries(said.skip.map((id) => [id, { enabled: false }]));
  return opts;
}

// A page's requests under way (a stream's — an EventSource, a WebSocket — not counted: it never ends): {n}.
const STREAMS = new Set(["eventsource", "websocket"]);
/** @param {Pw.Page} p @returns {{ n: number }} */
function inFlight(p) {
  const f = { n: 0 };
  const end = (/** @type {Pw.Request} */ r) => { if (!STREAMS.has(r.resourceType())) f.n = Math.max(0, f.n - 1); };
  p.on("request", (r) => { if (!STREAMS.has(r.resourceType())) f.n++; });
  p.on("requestfinished", end);
  p.on("requestfailed", end);
  return f;
}

// A page still, waited for at most ``most`` ms: nothing it asked for still loading, its fonts in, no change to its
// document for STILL ms and no animation running that ends (one that repeats for good never does) — what a fixed
// wait of ``most`` was for, over as soon as it's so. Never less than two frames drawn.
const STILL = 100;   // ms
/** @param {Pw.Page} p @param {{ n: number }} loading @param {number} most */
async function quiet(p, loading, most) {
  const until = Date.now() + most;
  const watching = await p.evaluate(async () => {
    const s = globalThis.__cbStill || (globalThis.__cbStill = { last: performance.now() });
    if (!s.watched) {
      s.watched = true;
      new MutationObserver(() => { s.last = performance.now(); }).observe(globalThis.document, { subtree: true, childList: true, attributes: true, characterData: true });
    }
    s.last = performance.now();
    for (let k = 0; k < 2; k++) await new Promise((ok) => { globalThis.requestAnimationFrame(() => { ok(undefined); }); });
    return true;
  }).catch(() => false);
  if (!watching) { const left = until - Date.now(); if (left > 0) await p.waitForTimeout(left); return; }   // (a page that can't be watched: the whole wait)
  while (Date.now() < until) {
    const still = await p.evaluate((/** @type {number} */ quietFor) => {
      const d = globalThis.document, s = globalThis.__cbStill;
      const moving = d.getAnimations().some((a) => a.playState === "running" && a.effect !== null && a.effect.getComputedTiming().iterations !== Infinity);
      return d.fonts.status === "loaded" && !moving && s !== undefined && performance.now() - s.last >= quietFor;
    }, STILL).catch(() => false);
    if (still && loading.n === 0) return;
    await p.waitForTimeout(Math.min(50, Math.max(0, until - Date.now())));
  }
}

// How long a page is given to show its "wait_for": at first, beside the others (the plan's "draw_wait", ms), then once
// more, drawn alone (three times that)
const DRAW_WAIT = 30000;   // ms

// Each page of a plan ({"servers", "pages", "wait_for", "settle"}: the job's "a11y") drawn in Chromium by Playwright,
// its servers started first, and visit(page, label) run on it once it's drawn and has settled — what axe-core and
// html-validate's pages as drawn read alike. A page that never shows its "wait_for" isn't visited: what's read of it
// would only be a page not drawn yet, so the run says which pages didn't draw and that it didn't run. {"pages": how many
// were visited} or {"error"}.
/** @param {DrawPlan} plan @param {(p: Pw.Page, label: string, at: number) => Promise<void>} visit @returns {Promise<{ pages: number, error?: undefined } | { error: string, pages?: undefined }>} */
async function drawEach(plan, visit) {
  // (Playwright from the job's "drawer" where the tool reading the pages isn't the one that draws them — html-validate's,
  // with the accessibility check's install — else the tool's own)
  const { chromium } = JOB.drawer ? cli.loaded(createRequire(path.join(JOB.drawer, "x.js")), "playwright") : need("playwright");
  let browser;
  try {
    browser = await chromium.launch(JOB.chromium ? { executablePath: JOB.chromium } : {});
  } catch (e) {
    return { error: `Chromium won't start for Playwright ('npx --prefix ${JOB.drawer || JOB.packages} playwright install chromium', or CALLBOARD_CHROMIUM: a Chromium of this computer's): ${String(e instanceof Error ? e.message : e).split("\n")[0]}` };
  }
  /** @type {Record<string, { url: string, stop(): void }>} */
  const servers = {};
  let pages = 0;
  /** @type {string[]} */
  const undrawn = [];   // (the pages that never drew: not visited)
  const first = Math.max(1, Number(plan.draw_wait) || DRAW_WAIT), alone = 3 * first;   // ms
  try {
    for (const [name, spec] of Object.entries(plan.servers || {})) servers[name] = await startServer(name, spec);
    const jobs = plan.pages || [];
    // (a page given "draw_wait" (DRAW_WAIT where the plan doesn't say) to show its "wait_for"; one that didn't, tried again once every page has had its turn,
    // one at a time and given three times that: a busy computer — the rest of the tests running beside — draws some pages
    // far later, and with nothing else drawing it has the computer to itself. One that never draws is still said.)
    const one = async (/** @type {PageJob} */ job, /** @type {number} */ at, wait = first, later = /** @type {Array<[PageJob, number]> | null} */ (null)) => {
      // bypassCSP: a page may forbid inline scripts, and what reads it (axe-core) is put in the page as one
      const ctx = await browser.newContext({ colorScheme: job.scheme === "dark" ? "dark" : "light", bypassCSP: true, viewport: { width: 1280, height: 900 } });
      try {
        if (job.storage) {
          await ctx.addInitScript((/** @type {Record<string, string>} */ o) => { try { for (const [k, v] of Object.entries(o)) localStorage.setItem(k, v); } catch { /* none */ } }, job.storage);
        }
        const p = await ctx.newPage();
        const loading = inFlight(p);
        const server = job.server ? servers[job.server] : undefined;
        await p.goto(job.url || `${server ? server.url : ""}${job.path || ""}`);
        // the page drawn (slower on a busy machine), then what it paints on the next frames
        if (plan.wait_for && !(await p.waitForSelector(plan.wait_for, { timeout: wait }).then(() => true, () => false))) {
          if (later) { later.push([job, at]); return; }
          undrawn.push(job.label || job.url || job.path || "");
          part(pages + undrawn.length, jobs.length);
          return;
        }
        // (then still: at most "settle", over as soon as nothing is loading, changing or moving — quiet)
        if (plan.settle) await quiet(p, loading, plan.settle);
        await visit(p, job.label || job.url || job.path || "", at);
        pages++;
        part(pages + undrawn.length, jobs.length);   // (each page as it's drawn and read)
      } finally {
        await ctx.close();
      }
    };
    // (as many pages at once as the job says — one tool's workers on this computer: most of a page's time is waiting
    // for it to draw and settle; four where it doesn't say)
    const atOnce = Math.max(1, Math.floor(Number(JOB.workers)) || 4);
    let next = 0;
    /** @type {Array<[PageJob, number]>} */
    const again = [];
    await Promise.all(Array.from({ length: Math.min(atOnce, jobs.length) }, async () => { for (let i = next++, j = jobs[i]; j; i = next++, j = jobs[i]) await one(j, i, first, again); }));
    for (const [j, i] of again) await one(j, i, alone);
  } finally {
    await browser.close();
    for (const s of Object.values(servers)) s.stop();
  }
  if (undrawn.length) return { error: `${undrawn.length} of ${(plan.pages || []).length} pages never drew (no ${plan.wait_for || "page"} in ${Math.round(first / 1000)} seconds, nor in ${Math.round(alone / 1000)} more, drawn alone: a busy computer, or a page that doesn't draw): ${shownPages(undrawn)}` };
  return { pages };
}

// (the pages a finding is on: the first three by name, the rest counted)
const shownPages = (/** @type {string[]} */ where) => where.slice(0, 3).join(", ") + (where.length > 3 ? ` and ${where.length - 3} more` : "");

// The parts of a page drawn only once they're opened (axe's "opened": a bubble, a drop-down list, a menu, a folded
// section): each control that opens one — the page checks' togglers (their template's inPage: aria-expanded, a
// <details>' summary), found the same way — opened in turn, what it opened checked (the element it controls, the
// <details> it opens, else what appeared beside it), then closed again. At most OPENED_MOST a page. [[what, violations]]
const OPENED_MOST = 40;
/** @param {Pw.Page} p @returns {Promise<Array<[string, { id: string, impact: string, help: string, nodes: string[] }[]]>>} */
async function opened(p, /** @type {{ n: number }} */ loading) {
  const { inPage } = pageChecks();
  await p.evaluate(inPage, []);
  /** @type {Array<{ tag: string, w: string, k: string, n?: number }>} */
  const closed = await p.evaluate(() => globalThis.__cb.list("toggle").filter((f) => !globalThis.__cb.open(globalThis.__cb.find("toggle", f))));
  /** @type {Array<[string, { id: string, impact: string, help: string, nodes: string[] }[]]>} */
  const out = [];
  for (const f of closed.slice(0, OPENED_MOST)) {
    const opener = await p.evaluate((/** @type {[{ tag: string, w: string, k: string, n?: number }]} */ [x]) => { const el = globalThis.__cb.find("toggle", x); if (!el) return false; el.click(); return true; }, [f]);
    if (!opener) continue;
    await quiet(p, loading, 250);   // (what it opens drawn, and its decorations painted: at most 250 ms, over once it's still)
    const got = await p.evaluate(async (/** @type {[{ tag: string, w: string, k: string, n?: number }, unknown]} */ [x, opts]) => {
      const el = globalThis.__cb.find("toggle", x);
      if (!el || !globalThis.__cb.open(el)) return null;
      const ctl = el.getAttribute("aria-controls"), by = ctl ? globalThis.document.getElementById(ctl) : null;
      const near = [el.nextElementSibling, el.parentElement && el.parentElement.querySelector("[role=listbox], [role=menu], [role=dialog]")];
      const region = el.tagName === "SUMMARY" ? el.parentElement : by && globalThis.__cb.shown(by) ? by : near.find((n) => n && globalThis.__cb.shown(n)) || null;
      if (!region) return null;
      return (await globalThis.axe.run({ include: [region] }, opts)).violations
        .map((v) => ({ id: v.id, impact: v.impact, help: v.help, nodes: v.nodes.map((n) => n.target.join(" ")) }));
    }, [f, axeOptions()]);
    if (got) out.push([f.w || f.tag.toLowerCase(), got]);
    // (closed again as it was opened, and Escape for a bubble or list that closes that way)
    await p.evaluate((/** @type {[{ tag: string, w: string, k: string, n?: number }]} */ [x]) => { const el = globalThis.__cb.find("toggle", x); if (el && globalThis.__cb.open(el)) el.click(); }, [f]);
    await p.keyboard.press("Escape").catch(() => {});
  }
  return out;
}

async function axe() {
  const source = fs.readFileSync(from.resolve("axe-core/axe.min.js"), "utf8");
  /** @type {Map<string, { id: string, el: string, impact: string, help: string, where: string[] }>} */
  const found = new Map();   // rule + element -> { id, el, impact, help, where: [] }
  // (the pages as drawn, kept for html-validate where the same run reads them — "capture": drawn once for both)
  /** @type {Array<[string, string] | undefined>} */
  const captured = [];
  const got = await drawEach(JOB.a11y || {}, async (p, label, at) => {
    if (JOB.capture) captured[at] = [label, await drawnHtml(p)];   // (before axe-core is put in it)
    await p.addScriptTag({ content: source });
    // (run in the page, not here: what it reads is the page's, through globalThis)
    /** @type {{ id: string, impact: string, help: string, nodes: string[] }[]} */
    const said = await p.evaluate(async (/** @type {unknown} */ opts) => (await globalThis.axe.run(globalThis.document, opts)).violations
      .map((v) => ({ id: v.id, impact: v.impact, help: v.help, nodes: v.nodes.map((n) => n.target.join(" ")) })), axeOptions());
    const keep = (/** @type {{ id: string, impact: string, help: string, nodes: string[] }[]} */ violations, /** @type {string} */ where) => {
      for (const v of violations) for (const el of v.nodes) {
        const key = `${v.id}\t${el}`;
        let one = found.get(key);
        if (!one) found.set(key, one = { id: v.id, el, impact: v.impact, help: v.help, where: [] });
        one.where.push(where);
      }
    };
    keep(said, label);
    if ((JOB.axe || {}).opened) for (const [what, violations] of await opened(p, inFlight(p))) keep(violations, `${label} · ${what} opened`);
  });
  if (JOB.capture) fs.writeFileSync(JOB.capture, JSON.stringify(got.error ? { error: got.error } : { pages: captured.filter((c) => c !== undefined) }));
  if (got.error) return { version: versionOf("axe-core"), error: got.error };
  const list = [...found.values()].sort((a, b) => a.id.localeCompare(b.id) || a.el.localeCompare(b.el));
  return { version: versionOf("axe-core"), pages: got.pages, findings: list.map((f) => ({ path: "", line: 0, col: 0, severity: IMPACT[f.impact] || "error",
    message: `${f.el}: ${f.help} (${f.impact}) on ${shownPages(f.where)}`, code: f.id })) };
}

// ---------------------------------------------------------------- the page checks
// The page checks' template (the job's "template": the person's own, in their MyStandards, else callboard/templates/
// pagechecks/pagechecks.js): what a project keeps a copy of (its own tests run it), run here on the
// job's "a11y" pages too, for a project that has no copy (someone else's: what a person's standard holds them to there)
async function probes() {
  const { run } = pageChecks(JOB.template);
  const got = await run(JOB.a11y || {}, { root: JOB.root, skip: JOB.skip, chromium: JOB.chromium, playwright: need("playwright") });
  return got.error ? got : { version: versionOf("playwright"), pages: got.pages, findings: (got.findings || []).map((f) => ({ path: "", line: 0, col: 0, ...f })) };
}

/** @type {Record<string, () => unknown>} */
const TOOLS = { stylelint, eslint, typescript, htmlvalidate, axe, pages: probes };

async function main() {
  const tool = TOOL ? TOOLS[TOOL] : undefined;
  if (!tool || !JOB_FILE) {
    console.error(`usage: node webcheck.js <${Object.keys(TOOLS).join("|")}> <job.json>`);
    return 2;
  }
  JOB = /** @type {Job} */ (cli.readJson(JOB_FILE));
  JOB.settings = JOB.settings || {};
  from = createRequire(path.join(JOB.packages, "x.js"));
  typedFrom = createRequire(path.join(JOB.typed || JOB.packages, "x.js"));
  // The tools that read the targets themselves (eslint-plugin-compat, doiuse) read the same list, by the variable
  // Browserslist looks at first.
  // (several layers name the targets: the browsers of each, together — said one by one, so no layer's "not" takes
  // another's away)
  const layers = JOB.layers || [];
  if (layers.length) {
    /** @type {Set<string>} */
    const all = new Set();
    try {
      for (const queries of layers) for (const b of need("browserslist")(queries, { path: JOB.packages })) all.add(b);
      JOB.targets = [...all].sort();
    } catch { /* (a tool that never reads the targets, installed without Browserslist: TypeScript) */ }
  }
  process.env.BROWSERSLIST = JOB.targets.join(", ");
  /** @type {unknown} */
  let got;
  try {
    got = await tool();
  } catch (e) {
    got = { error: String(e instanceof Error ? e.message : e).split("\n")[0] };
  }
  process.stdout.write(JSON.stringify(got));
  return 0;
}

if (require.main === module) main().then((code) => { process.exitCode = code; }, (/** @type {unknown} */ e) => { console.error(e instanceof Error ? e.message : e); process.exitCode = 2; });
