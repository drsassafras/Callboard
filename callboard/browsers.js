#!/usr/bin/env node
// The target browsers, worked out (callboard/browsers.py): node browsers.js <job.json>, the job {"packages": a folder
// whose node_modules has browserslist, "regions": [caniuse's region codes, "" the world], "sets": {name: [[query, …], …]}}
// — a set is one list of Browserslist queries for each layer that sets one, and the browsers it names are every layer's
// together (more browsers to support is stricter, so no layer drops one another keeps). Printed, as JSON: {name:
// {"browsers": ["chrome 131", …], "coverage": {region: percent of the people browsing there}, "error"}}.
"use strict";
const cli = require("./cli.js");
cli.front(process.argv.slice(2), "node callboard/browsers.js", "The target browsers, worked out (callboard/browsers.py runs this).",
  ["node callboard/browsers.js <job.json>     # each set's browsers and coverage, as JSON on stdout"]);
const path = require("path");
const { createRequire } = require("module");
/** @typedef {{ packages: string, regions: string[], sets: Record<string, string[][]>, support?: { targets: string, features: Record<string, string[]> }, dates?: string[] }} Job */
const JOB = /** @type {Job} */ (cli.readJson(cli.needed(process.argv.slice(2), 0, "node callboard/browsers.js", "the job file")));
const browserslist = cli.loaded(createRequire(path.join(JOB.packages, "package.json")), "browserslist");
/** @type {Record<string, unknown>} */
const out = {};
/** @type {Record<string, { browsers: string[], coverage: Record<string, number | null>, error?: string }>} */
const sets = {};
for (const [name, layers] of Object.entries(JOB.sets)) {
  try {
    /** @type {Set<string>} */
    const all = new Set();
    for (const queries of layers) for (const b of browserslist(queries, { path: JOB.packages })) all.add(b);
    const browsers = [...all].sort();
    /** @type {Record<string, number | null>} */
    const coverage = {};
    for (const region of JOB.regions) {
      try { coverage[region] = Math.round(browserslist.coverage(browsers, region || undefined) * 10) / 10; } catch { coverage[region] = null; }
    }
    out[name] = sets[name] = { browsers, coverage };
  } catch (e) {
    out[name] = sets[name] = { browsers: [], coverage: {}, error: e instanceof Error ? e.message : String(e) };
  }
}
// the usage data the shares are from: caniuse-lite as installed beside Browserslist, its version and the newest browser
// release it knows (how old the data is)
try {
  const from = createRequire(createRequire(path.join(JOB.packages, "package.json")).resolve("browserslist"));
  let newest = 0;
  for (const a of Object.values(cli.loaded(from, "caniuse-lite").agents)) for (const t of Object.values((a && a.release_date) || {})) if (t && t * 1000 <= Date.now() && t > newest) newest = t;
  out["data:"] = { version: cli.loaded(from, "caniuse-lite/package.json").version, date: newest };
} catch { out["data:"] = { version: "", date: 0 }; }
// how far a feature of the web reaches ("support": {"targets": the name of a set above, "features": {name: [MDN paths,
// every one needed]}}): MDN's compatibility data, as installed beside Browserslist, against every browser version
// caniuse counts. Printed under "support:": {name: {"coverage": {region: percent of the people browsing there whose
// browser has every one}, "without": {region: percent whose browser MDN says lacks one}, "missed": {region: percent on
// a version of the set that lacks one}, "lacking": [the set's versions that lack one], "targets": how many the set has, "since":
// {browser: the version each path is in from, the newest of them}, "unknown": the set's versions of a browser MDN has
// no data for}}. A version is in it only by a support statement with no flag, prefix, other name or partial
// implementation, not removed since; a browser MDN has no data for isn't counted among the people it reaches.
if (JOB.support) {
  const support = JOB.support;
  /** @type {Record<string, unknown>} */
  const got = {};
  try {
    const from = createRequire(path.join(JOB.packages, "package.json"));
    const bcd = cli.loaded(from, "@mdn/browser-compat-data"), agents = cli.loaded(createRequire(from.resolve("browserslist")), "caniuse-lite").agents;
    /** @type {Record<string, string>} */
    const BCD = { chrome: "chrome", edge: "edge", firefox: "firefox", safari: "safari", opera: "opera", ios_saf: "safari_ios",
      and_chr: "chrome_android", and_ff: "firefox_android", samsung: "samsunginternet_android", op_mob: "opera_android", android: "webview_android" };
    const num = (/** @type {unknown} */ v) => parseFloat(String(v).replace("≤", ""));
    // (compat: MDN's data for a feature)
    /** @param {BcdCompat} compat @param {string} name @param {string} version */
    const has = (compat, name, version) => {
      const bcdName = BCD[name], said = bcdName ? compat.support[bcdName] : undefined, v = num(String(version).split("-")[0]);
      if (said === undefined || Number.isNaN(v)) return false;
      return /** @type {BcdStatement[]} */ ([]).concat(said).some((st) => {
        if (!st || st.flags || st.prefix || st.alternative_name || st.partial_implementation) return false;
        const added = st.version_added;
        if (added === true) return true;
        if (!added || added === "preview") return false;
        const removed = typeof st.version_removed === "string" ? num(st.version_removed) : null;
        return num(added) <= v && !(removed !== null && removed <= v);
      });
    };
    /** @type {Array<[string, string]>} */
    const every = [];
    for (const [id, a] of Object.entries(agents)) for (const v of Object.keys((a && a.usage_global) || {})) every.push([id, v]);
    const targets = (sets[support.targets] || { browsers: [] }).browsers;
    // (a feature by its path: html.elements.dialog)
    /** @param {string} p @returns {BcdCompat | undefined} */
    const compatOf = (p) => {
      /** @type {BcdNode} */
      let o = bcd;
      for (const k of p.split(".")) {
        const next = o[k];
        if (!next || typeof next !== "object") return undefined;
        o = /** @type {BcdNode} */ (next);
      }
      return o.__compat;
    };
    for (const [name, paths] of Object.entries(support.features)) {
      const found = paths.map(compatOf), missing = found.findIndex((c) => !c);
      if (missing >= 0) { got[name] = { error: "MDN has no " + paths[missing] }; continue; }
      const compats = /** @type {BcdCompat[]} */ (found);
      const ok = (/** @type {string} */ id, /** @type {string} */ v) => compats.every((c) => has(c, id, v));
      const known = targets.filter((t) => BCD[t.split(" ")[0] || ""]), lacking = known.filter((t) => { const [id = "", v = ""] = t.split(" "); return !ok(id, v); });
      const share = (/** @type {string[]} */ list) => {
        /** @type {Record<string, number | null>} */
        const by = {};
        for (const region of JOB.regions) {
          try { by[region] = Math.round(browserslist.coverage(list, region || undefined) * 10) / 10; } catch { by[region] = null; }
        }
        return by; };
      const coverage = share(every.filter(([id = "", v = ""]) => ok(id, v)).map(([id, v]) => id + " " + v));
      const without = share(every.filter(([id = "", v = ""]) => BCD[id] && !ok(id, v)).map(([id, v]) => id + " " + v));
      /** @type {Record<string, unknown>} */
      const since = {};
      for (const b of ["chrome", "edge", "firefox", "safari"]) {
        const firsts = compats.map((c) => /** @type {BcdStatement[]} */ ([]).concat(c.support[b] || []).find((st) => st && !st.flags && !st.prefix && !st.alternative_name && !st.partial_implementation && !st.version_removed));
        since[b] = firsts.every((st) => st && st.version_added) ? firsts.map((st) => st && st.version_added).reduce((a, x) => (x === true || num(a) >= num(x) ? a : x)) : null;
      }
      got[name] = { coverage, without, missed: share(lacking), lacking, unknown: targets.filter((t) => !BCD[t.split(" ")[0] || ""]), targets: targets.length, since };
    }
  } catch (e) { got[""] = { error: e instanceof Error ? e.message : String(e) }; }
  out["support:"] = got;
}
// the day each asked version came out ("dates": ["safari 15.4", …]): caniuse's, by the version or the range that holds it
if (JOB.dates) {
  /** @type {Record<string, number | null>} */
  const got = {};
  try {
    const from = createRequire(createRequire(path.join(JOB.packages, "package.json")).resolve("browserslist"));
    const agents = cli.loaded(from, "caniuse-lite").agents, num = (/** @type {string | undefined} */ v) => String(v).split(".").map(Number);
    const le = (/** @type {number[]} */ a, /** @type {number[]} */ b) => { for (let i = 0; i < Math.max(a.length, b.length); i++) { const x = a[i] || 0, y = b[i] || 0; if (x !== y) return x < y; } return true; };
    for (const asked of JOB.dates) {
      const [id = "", v] = asked.split(" "), dates = (agents[id] || {}).release_date || {};
      let best = null;
      for (const [key, t] of Object.entries(dates)) {
        if (!t) continue;
        const [lo, hi] = key.split("-"), top = num(hi || lo);
        if (key === v || (le(num(lo), num(v)) && le(num(v), top))) { best = t; break; }
        if (le(top, num(v)) && (best === null || t > best)) best = t;   // (not named: the newest one before it)
      }
      got[asked] = best;
    }
  } catch { /* (no data: no dates) */ }
  out["dates:"] = got;
}
process.stdout.write(JSON.stringify(out));
