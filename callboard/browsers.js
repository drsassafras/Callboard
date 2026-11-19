#!/usr/bin/env node
// The target browsers, worked out (callboard/browsers.py): node browsers.js <job.json>, the job {"packages": a folder
// whose node_modules has browserslist, "regions": [caniuse's region codes, "" the world], "sets": {name: [[query, …], …]}}
// — a set is one list of Browserslist queries for each layer that sets one, and the browsers it names are every layer's
// together (more browsers to support is stricter, so no layer drops one another keeps). Printed, as JSON: {name:
// {"browsers": ["chrome 131", …], "coverage": {region: percent of the people browsing there}, "error"}}.
"use strict";
require("./cli.js").front(process.argv.slice(2), "node callboard/browsers.js", "The target browsers, worked out (callboard/browsers.py runs this).",
  ["node callboard/browsers.js <job.json>     # each set's browsers and coverage, as JSON on stdout"]);
const fs = require("fs");
const path = require("path");
const { createRequire } = require("module");
const JOB = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const browserslist = createRequire(path.join(JOB.packages, "package.json"))("browserslist");
const out = {};
for (const [name, layers] of Object.entries(JOB.sets)) {
  try {
    const all = new Set();
    for (const queries of layers) for (const b of browserslist(queries, { path: JOB.packages })) all.add(b);
    const browsers = [...all].sort();
    const coverage = {};
    for (const region of JOB.regions) {
      try { coverage[region] = Math.round(browserslist.coverage(browsers, region || undefined) * 10) / 10; } catch { coverage[region] = null; }
    }
    out[name] = { browsers, coverage };
  } catch (e) {
    out[name] = { browsers: [], coverage: {}, error: String(e.message || e) };
  }
}
// the usage data the shares are from: caniuse-lite as installed beside Browserslist, its version and the newest browser
// release it knows (how old the data is)
try {
  const from = createRequire(createRequire(path.join(JOB.packages, "package.json")).resolve("browserslist"));
  let newest = 0;
  for (const a of Object.values(from("caniuse-lite").agents)) for (const t of Object.values(a.release_date || {})) if (t && t * 1000 <= Date.now() && t > newest) newest = t;
  out["data:"] = { version: from("caniuse-lite/package.json").version, date: newest };
} catch { out["data:"] = { version: "", date: 0 }; }
// the day each asked version came out ("dates": ["safari 15.4", …]): caniuse's, by the version or the range that holds it
if (JOB.dates) {
  const got = {};
  try {
    const from = createRequire(createRequire(path.join(JOB.packages, "package.json")).resolve("browserslist"));
    const agents = from("caniuse-lite").agents, num = (v) => String(v).split(".").map(Number);
    const le = (a, b) => { for (let i = 0; i < Math.max(a.length, b.length); i++) { const x = a[i] || 0, y = b[i] || 0; if (x !== y) return x < y; } return true; };
    for (const asked of JOB.dates) {
      const [id, v] = asked.split(" "), dates = (agents[id] || {}).release_date || {};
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
