#!/usr/bin/env node
// The style sample's pictures (callboard/style.py sample starts the demos and runs this; not run by hand): each look that
// differs from the style guide, found on the demo's pages and photographed Before (the app as approved) and After (now),
// in each theme and mode, and the two compared pixel for pixel.
//
//     node callboard/style-sample.js <out dir>        # reads <out>/plan.json (callboard/style.py writes it)
//
// The Before is the same demo's data with the approved app's pages, scripts, styles and themes: its requests for those
// go to the Before demo (plan.before), everything else to the After one, so both sides draw the same data. Both sides
// see the same moment (plan.time), so "3 min ago" reads alike, and the same data: the first answer to each of the app's
// data requests is kept and given to every page after it (callboard/still.js frozen), and asked for once the page's fonts
// are in (fontsFirst: nothing measured in a fallback font). Every picture is taken still (still.js
// SHOT: no animation, transition or caret), so a look photographed twice comes out the same. A page that didn't finish
// drawing (still.js unfinished: something its security policy blocked, or its own "Loading…" still showing: plan.not_drawn)
// is opened once more; if it still hasn't, its pictures say the capture failed (failed: {side: why}), and they're not
// compared: what differs there isn't a change in the look.
//
// Needs Playwright (the project's own install, plan.packages; style.py passes NODE_PATH too). It says how it's going on stdout, a line of JSON each, for style.py's progress bar (callboard/progress.py):
// {"total": n} first, {"page": "<what was looked at>"} after each page, {"partial": {"shots", "done": [id, ...]}} each
// time more looks have all their pictures (callboard/style.py review shows those while the rest are taken), and last
// {"shots": {"<id>": [{"label", "before", "after", "same", "diff", "failed"?, "placed"?}, ...]}}: the pictures of each look,
// two by two (placed: the sides the look isn't on, cropped round the same part of their page: anchor).
// Node runs this (its globals); what a function given to the page reads is the page's, through globalThis.
"use strict";
const cli = require("./cli.js");
cli.front(process.argv.slice(2), "node callboard/style-sample.js", "The style sample's pictures (callboard/style.py sample runs this; not run by hand).",
  ["node callboard/style-sample.js <out dir>     # reads <out dir>/plan.json (callboard/style.py writes it)"]);
const crypto = require("crypto");
const fs = require("fs");
const os = require("os");
const path = require("path");
const { createRequire } = require("module");
const { SHOT, isData, ofData, dataAt, frozen, fontsFirst, settle, watch, unfinished, crops } = require("./still.js");

const OUT = cli.needed(process.argv.slice(2), 0, "node callboard/style-sample.js", "the folder to draw in");
// (the plan, and what's in it — its looks, items and scenes — JSON from callboard/style.py; a page, a context, a
// browser: Playwright's, as dev/web.d.ts writes down what of it the dev tools use)
/** @typedef {{ theme: string, mode: string, name?: string }} Look */
/** @typedef {{ do: string, target: string, text?: string, json?: unknown }} Step */
/** @typedef {{ page: string, steps: Step[] }} Scene */
// (a look, as callboard/style.py finds it: how it's found on a page — by selector, an animation's name, a style
// written on an element — or a file's, the pages', and what's put on it to show it: states, frames, a part opened)
/**
 * @typedef {{ how: string, selectors?: string[], name?: string, pattern?: string, open?: string, states?: Array<[string, string[]]>,
 *   frames?: Array<number | null>, width?: number, media?: Record<string, unknown> | null, path?: string, instead?: string,
 *   files?: { before: string | null, after: string | null } }} Find
 */
/** @typedef {{ id: number, state: string, look: string, was?: unknown, now?: unknown, side: string, find: Find }} Item */
/**
 * @typedef {{ packages?: string, data?: string, opens?: Record<string, { part: string, by: string, id?: string }>, scenes?: Record<string, Scene>,
 *   step_ms?: number, task_ms?: number, before?: string | null, after: string, not_drawn?: string[], time: number, store?: string,
 *   cache?: string, cache_key?: string, items: Item[], looks: Look[], pages: string[], first?: string, fixed: string[] }} Plan
 */
const plan = /** @type {Plan} */ (cli.readJson(path.join(OUT, "plan.json")));
// Playwright: the project's own install (plan.packages: [style] packages), else one node finds by itself
const { chromium } = (() => {
  try { return cli.loaded(createRequire(path.join(plan.packages || process.cwd(), "x.js")), "playwright"); } catch {
    /** @type {unknown} */
    const found = require("playwright");
    return /** @type {Packages["playwright"]} */ (found);
  }
})();
dataAt(plan.data);
const say = (/** @type {Record<string, unknown>} */ o) => process.stdout.write(JSON.stringify(o) + "\n");
const lookName = (/** @type {Look} */ l) => l.name || (l.theme + " " + l.mode);
/** @type {Record<string, { part: string, by: string, id?: string }>} */
const PARTS = plan.opens || {};
// A scene ([style] scenes: callboard/style.py read_scenes): a page as it is once something's done on it, by its name in
// plan.pages — {page, steps: [{do: "click" | "fill" | "data" | "answer", target, text?, json?}]}. Its data steps and
// answers go into the routes before the page opens (the data merged into the answer every picture has, for this page
// alone; an answer given in place of the demo's, whatever the method), its clicks and fills are done once it's drawn.
/** @type {Record<string, Scene>} */
const SCENES = plan.scenes || {};
const pageOf = (/** @type {string} */ pg) => (SCENES[pg] ? SCENES[pg].page : pg);
const pageName = (/** @type {string} */ pg) => "/" + pageOf(pg) + (SCENES[pg] ? " (" + pg + ")" : "");
// (a: what the data was, b: what's merged in — an object's keys each merged, anything else put in its place)
/** @type {(a: unknown, b: unknown) => unknown} */
const merged = (a, b) => {
  if (!a || !b || typeof a !== "object" || typeof b !== "object" || Array.isArray(a) || Array.isArray(b)) return b;
  const was = /** @type {Record<string, unknown>} */ (a), more = /** @type {Record<string, unknown>} */ (b);
  return Object.fromEntries([...new Set([...Object.keys(was), ...Object.keys(more)])].map((k) => [k, k in more ? merged(was[k], more[k]) : was[k]]));
};
/** @param {Scene | undefined} scene @returns {((url: string, got: import("./still.js").Answer) => import("./still.js").Answer) | undefined} */
function sceneData(scene) {
  const steps = ((scene && scene.steps) || []).filter((s) => s.do === "data");
  if (!steps.length) return undefined;
  return (url, got) => {
    const at = steps.filter((s) => new URL(url).pathname === s.target);
    if (!at.length) return got;
    /** @type {unknown} */
    let body;
    try { body = JSON.parse(Buffer.from(got.body).toString("utf-8")); } catch { return got; }   // (not JSON: as it is)
    for (const s of at) body = merged(body, s.json);
    return { ...got, body: Buffer.from(JSON.stringify(body)) };
  };
}
const answerOf = (/** @type {Scene | undefined} */ scene, /** @type {URL} */ u) => ((scene && scene.steps) || []).find((s) => s.do === "answer" && u.pathname === s.target);
// The scene's clicks and fills, in order, each once the page has drawn what the one before it did: "" when they're all
// done, else why not (what a step had nothing to act on), and the pictures say so (failed) rather than compare a page
// that isn't the scene.
/** @param {Pw.Page} p @param {Scene} scene @param {Job} [job] */
async function act(p, scene, job) {
  for (const s of scene.steps) {
    if (s.do !== "click" && s.do !== "fill") continue;
    const step = "the scene's step \"" + s.do + " " + s.target + "\"";
    if (job) job.step = step;
    const el = p.locator(s.target).first();
    try {
      if (s.do === "click") await el.click({ timeout: WAIT });
      else await el.fill(s.text || "", { timeout: WAIT });
    } catch {
      return step + " had nothing to " + (s.do === "click" ? "click" : "fill in");
    }
    // (what the step started, drawn: a page that stops answering after it — a dialog it opened, a wait that never
    // ends — is a step that couldn't be done, not a sample that waits for ever: STEP)
    try {
      await p.waitForTimeout(WAIT / 4);
      await settle(p);
    } catch (e) {
      return step + " left the page not answering: " + why(e);
    }
  }
  return "";
}
const WAIT = 2000;   // the page's first draw and its decorations (a decoration script paints on the next frames)
// Nothing waits for ever. STEP: the longest any one call to the browser may take (a page, its context, its devtools
// session: bounded) — beyond Playwright's own limits (a page opened, 30 s; a picture, 15 s), which some of its waits
// haven't (a script run in the page, a context closed): one that doesn't answer in that time is an error, said on the
// look it was for. TASK: the longest one task of the queue may take (a page looked through, a look's pictures, a whole
// page, a file), for each look it photographs: one past it is given up — its pictures say why, at which step — and the
// queue goes on to the next (queue). A test gives less of both (plan.step_ms, plan.task_ms).
const STEP = plan.step_ms || 60000;
const TASK = plan.task_ms || 3 * 60000;
const why = (/** @type {unknown} */ e) => (String(e instanceof Error ? e.message : e).split("\n")[0] || "").slice(0, 300);
/** @typedef {{ ctxs: Set<Pw.Context>, step: string, side: string, dead: boolean }} Job */
// (Playwright's objects whose calls are bounded, and what they give back bounded too: a context's pages, a page's context)
const BOUNDED = ["Browser", "BrowserContext", "Page", "CDPSession"];
/** @template T @param {T} obj @returns {T} */
function bounded(obj) {
  if (!obj || typeof obj !== "object") return obj;
  const kind = obj.constructor ? obj.constructor.name : "";
  if (!BOUNDED.includes(kind)) return obj;
  return new Proxy(obj, {
    get(t, k) {
      /** @type {unknown} */
      const v = Reflect.get(t, k);
      if (typeof v !== "function" || typeof k !== "string") return v;
      return (/** @type {unknown[]} */ ...a) => {
        /** @type {unknown} */
        const r = v.apply(t, a);
        if (!(r instanceof Promise)) return bounded(r);
        /** @type {ReturnType<typeof setTimeout> | undefined} */
        let timer;
        const late = new Promise((_, no) => { timer = setTimeout(() => no(new Error(`the browser didn't answer within ${STEP / 1000} s (${kind}.${k})`)), STEP); });
        return Promise.race([r, late]).then(bounded).finally(() => clearTimeout(timer));
      };
    },
  });
}
const SIDES = plan.before ? ["before", "after"] : ["after"];
const sideName = (/** @type {string} */ side) => (side === "before" ? "Before" : "After");
const AFTER = new URL(plan.after).origin;
const NOT_DRAWN = plan.not_drawn || [];   // ([style] not_drawn: what a page says before it's drawn, "Loading…")

// side "before": the approved app whole (its pages, scripts, styles, themes and its server's headers, all from the
// Before demo: callboard/style.py before_tree, committed code run as it is) over today's data — never part of one with
// part of the other, which a browser refuses (a page's integrity hashes and nonces are its own server's). Everything
// asked of the data's path goes to the After's demo, whatever its method: a GET given the answer every picture is
// (frozen), a POST (a scan the page starts, say) sent there too — sent to the Before's own demo, the page would
// wait on a scan of that server's while being shown the other's state, and draw "Scanning…". {ctx, p,
// failed}: failed, why the page didn't finish drawing (still.js unfinished), when it still hadn't the second time it
// was opened ("" when it had).
/** @type {Map<string, Promise<import("./still.js").Answer | null>>} */
const ANSWERS = new Map();   // the app's data, as first answered: every page of the sample is given the same (still.js)
// job: the task it's for (queue), which closes the context should the task be given up, and is told the step it's at.
/** @typedef {{ ctx: Pw.Context, p: Pw.Page, failed: string, loaded?: Array<Promise<[string, string | null]>> }} Opened */
/** @param {Pw.Browser} browser @param {Look} look @param {string} page @param {number} width @param {string} side @param {Record<string, unknown> | null} [media] @param {Job} [job] @param {boolean} [again]
 * @returns {Promise<Opened>} */
async function open(browser, look, page, width, side, media, job, again) {
  if (job) { job.side = side; job.step = "opening " + pageName(page) + ", " + sideName(side); }
  const ctx = await browser.newContext({ viewport: { width, height: 900 }, deviceScaleFactor: 2, colorScheme: look.mode, ...(media || {}) });
  if (job) job.ctxs.add(ctx);
  try { return await drawnIn(browser, ctx, look, page, width, side, media, job, again); }
  catch (e) { await ctx.close().catch(() => {}); throw e; }   // (a page that didn't open: its context not left open)
}
/** @param {Pw.Browser} browser @param {Pw.Context} ctx @param {Look} look @param {string} page @param {number} width @param {string} side @param {Record<string, unknown> | null} [media] @param {Job} [job] @param {boolean} [again]
 * @returns {Promise<Opened>} */
async function drawnIn(browser, ctx, look, page, width, side, media, job, again) {
  await ctx.clock.setFixedTime(plan.time);
  // the theme, put on as the app keeps it ([style] theme_store: its localStorage key); with none, the browser's light or dark alone
  if (plan.store) await ctx.addInitScript((/** @type {[string, Look]} */ [key, o]) => { try { localStorage.setItem(key, JSON.stringify(o)); } catch { /* none */ } }, [plan.store, { theme: look.theme, mode: look.mode }]);
  await fontsFirst(ctx);
  await watch(ctx);
  const scene = SCENES[page];
  const data = scene ? frozen(ANSWERS, sceneData(scene)) : frozen(ANSWERS);
  await ctx.route("**/*", async (route) => {
    const req = route.request(), u = new URL(req.url());
    if (u.origin !== AFTER) return route.continue();
    const answer = answerOf(scene, u);
    if (answer) return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(answer.json) });
    if (side === "before" && !ofData(req)) {
      try {
        return await route.fulfill({ response: await route.fetch({ url: (plan.before || "") + u.pathname + u.search }) });
      } catch { return route.abort(); }
    }
    return isData(req) ? data(route) : route.continue();
  });
  const p = await ctx.newPage();
  p.on("dialog", (d) => d.dismiss().catch(() => {}));   // (an alert or confirm the page opens: shut, never left to hold the page)
  /** @type {Array<Promise<[string, string | null]>>} */
  const loaded = [];   // (everything the page was given, by its content: what its pictures are kept under — pageKey)
  if (CACHE) p.on("response", (r) => { loaded.push(heard(r)); });
  await p.goto(plan.after + "/" + pageOf(page));
  await p.waitForTimeout(again ? WAIT * 3 : WAIT);
  await settle(p);
  const failed = await unfinished(p, NOT_DRAWN);
  // (a scene: its steps done on the page once it's drawn. A step with nothing to act on in the Before — the approved app
  // hasn't the button a new look's scene presses — isn't a capture that failed: the Before is the app as approved, and
  // the look, not on it, is pictured round the same part of its page; in the After it is, and said)
  const missed = scene ? await act(p, scene, job) : "";
  const stuck = failed || (side === "before" ? "" : missed);
  if (stuck && !again) {   // (once more, given longer: a page caught before it was drawn, or a policy changed meanwhile)
    await ctx.close().catch(() => {});
    return open(browser, look, page, width, side, media, job, true);
  }
  return { ctx, p, failed: stuck ? (side === "before" ? "Before: " : "After: ") + stuck : "", loaded };
}
// The pictures kept from one sample to the next (plan.cache: the folder; callboard/style.py prepare). A look's pictures on
// a page, in a theme, at a width, are kept under a key made of everything that drew them: the look as it is (state,
// was, now, where it's found), the page, theme, mode, width and media, the tools and settings that draw it (plan.cache_key:
// callboard/style.py), the browser, and every answer each side's page was given as it opened (its pages, scripts,
// styles, fonts, images and its data, each by its SHA-256, byte for byte). Anything that changes any of them changes the
// key, so a picture is never shown for a page that would now draw otherwise; a demo whose data differs at each start
// (times, ports, paths) has nothing kept. A page that went on to load more once open (a hover's image, say), or whose
// answers couldn't all be read, or that didn't finish drawing, isn't kept.
const CACHE = plan.cache || "";
let BROWSER = "";   // (the browser's version: part of every key)
const sha = (/** @type {string | Buffer} */ x) => crypto.createHash("sha256").update(x).digest("hex");
// One answer the page was given: [what was asked, its content's SHA-256] (null: it couldn't be read, so the page isn't kept).
/** @param {Pw.Response} r @returns {Promise<[string, string | null]>} */
async function heard(r) {
  let asked = String(r.url());
  try { const u = new URL(asked); if (u.origin === AFTER) asked = u.pathname + u.search; } catch { /* as it is */ }
  asked = r.request().method() + " " + asked + " " + r.status();
  if (r.status() >= 300 && r.status() < 400) return [asked, "to " + (r.headers().location || "")];
  /** @type {ReturnType<typeof setTimeout> | undefined} */
  let timer;
  /** @type {Promise<null>} */
  const late = new Promise((ok) => { timer = setTimeout(() => ok(null), 3000); });   // (a stream that never ends: not read)
  try { const b = await Promise.race([r.body(), late]); return [asked, b ? sha(b) : null]; }
  catch { return [asked, null]; }
  finally { clearTimeout(timer); }
}
// The key of a page's pictures as both sides opened it, and how many answers it took; null if it can't be kept.
/** @param {Record<string, Opened | undefined>} opened @param {Look} look @param {string} pg @param {string} key @returns {Promise<{ key: string, counts: Record<string, number> } | null>} */
async function pageKey(opened, look, pg, key) {
  /** @type {Record<string, string[]>} */
  const given = {};
  /** @type {Record<string, number>} */
  const counts = {};
  for (const side of SIDES) {
    const o = opened[side];
    if (!o || !o.loaded) return null;
    const got = await Promise.all([...o.loaded]);
    if (got.some(([, h]) => h === null)) return null;
    counts[side] = got.length;
    given[side] = got.map(([a, h]) => a + " " + h).sort();
  }
  return { key: sha(JSON.stringify([plan.cache_key, BROWSER, look.theme, look.mode, pg, key, given])), counts };
}
// Whether either side was given more once its key was taken (something its looks' states or a scroll loaded).
/** @param {Record<string, Opened | undefined>} opened @param {Record<string, number>} counts */
const loadedMore = (opened, counts) => SIDES.some((sd) => { const o = opened[sd]; return !o || !o.loaded || o.loaded.length !== counts[sd]; });
/** @param {string} page @param {Item} it */
const itemKey = (page, it) => sha(JSON.stringify([page, it.state, it.look, it.was, it.now, it.side, it.find]));
// A look's pictures on a page, two by two (pair), as said on stdout: Before and After and how they compare
/**
 * @typedef {{ label: string, before: string | null, after: string | null, same: boolean, diff?: string | null, px?: number, areas?: number,
 *   clip?: unknown, aligned?: boolean, caught?: boolean, failed?: Record<string, string>, placed?: string[], error?: string, unseen?: boolean }} Pair
 */
// (what shoot took of one look on both sides: each side's picture, where it was cropped, whether they line up)
/** @typedef {{ clip?: Clip | null, aligned?: boolean, clips?: Record<string, Clip>, placed?: string[], before?: string | null, after?: string | null }} Shot */
/** @typedef {{ x: number, y: number, width: number, height: number }} Clip */
// (one picture of a look on a page — one state, one frame — as it's taken, and then its pair)
/**
 * @typedef {{ it: Item, pg: string, g: Shot, label: string, part: string, error?: string, caught?: boolean, shows?: boolean | null,
 *   pair?: Pair | null, restored?: boolean }} Taken
 */
// A look's kept pictures, put in this sample under its own number: its entries ({label, part, pair}), or null.
/** @param {string} page @param {Item} it @returns {Array<{ label: string, part: string, pair: Pair }> | null} */
function keptBefore(page, it) {
  const k = itemKey(page, it);
  /** @type {{ id: number, files: Record<string, string>, got: Array<{ label: string, part: string, pair: Pair }> }} */
  let e;
  try { e = /** @type {typeof e} */ (cli.readJson(path.join(CACHE, k + ".json"))); } catch { return null; }
  const from = "look" + e.id + "-", to = "look" + it.id + "-";
  try {
    for (const [name, file] of Object.entries(e.files)) {
      fs.copyFileSync(path.join(CACHE, file), path.join(OUT, to + name.slice(from.length)));
      const now = new Date();
      fs.utimesSync(path.join(CACHE, file), now, now);   // (used: kept longer — callboard/style.py prunes what's long unused)
    }
    const now = new Date();
    fs.utimesSync(path.join(CACHE, k + ".json"), now, now);
  } catch { return null; }   // (a picture of it gone: taken again)
  /** @template {string | null | undefined} F @param {F} f @returns {F | string} */
  const renamed = (f) => (typeof f === "string" && f.startsWith(from) ? to + f.slice(from.length) : f);
  return e.got.map((x) => ({ ...x, pair: { ...x.pair, before: renamed(x.pair.before), after: renamed(x.pair.after), diff: renamed(x.pair.diff) } }));
}
// A look's pictures on this page, kept for the next sample: only a fair capture of every one of them.
/** @param {string} page @param {Item} it @param {Taken[]} got */
function keep(page, it, got) {
  if (!got.length || got.some((x) => x.error || !x.pair || x.pair.error || x.pair.failed)) return;
  const k = itemKey(page, it);
  /** @type {Record<string, string>} */
  const files = {};
  try {
    fs.mkdirSync(CACHE, { recursive: true });
    for (const x of got) for (const f of x.pair ? [x.pair.before, x.pair.after, x.pair.diff] : []) {
      if (typeof f !== "string" || files[f]) continue;
      const file = k + "-" + Object.keys(files).length + ".png";
      fs.copyFileSync(path.join(OUT, f), path.join(CACHE, file));
      files[f] = file;
    }
    const tmp = path.join(CACHE, k + ".json." + process.pid);
    fs.writeFileSync(tmp, JSON.stringify({ id: it.id, files, got: got.map((x) => ({ label: x.label, part: x.part, pair: x.pair })) }));
    fs.renameSync(tmp, path.join(CACHE, k + ".json"));
  } catch { /* not kept: taken again next time */ }
}
// What kept a page's pictures from being fair, of the sides given ({side: {failed}}): {side: why}, or null.
/** @param {Record<string, { failed?: string } | null | undefined>} opened @returns {Record<string, string> | null} */
const failures = (opened) => {
  const f = Object.fromEntries(Object.entries(opened).flatMap(([sd, o]) => (o && o.failed ? [[sd, o.failed]] : [])));
  return Object.keys(f).length ? f : null;
};

// Marks the first element on the page that wears the look, and is drawn; false if there's none. A look in a part the
// page draws only once it's opened (f.open: callboard/style.py OPENS) is looked for with that part open — an info bubble,
// opened from each ⓘ on the page in turn until one shows the look — and the bubble itself is marked, so its picture is
// the whole bubble (and the mark lasts: the page's refresh writes the bubble's words again). want: the ⓘ the other side
// opened ({id, index}), opened here too, its bubble marked whether it wears the look or not (the Before may not have
// it at all). Then {opened: {id, index}}, the part left open for the pictures (shut closes it).
/** @param {Pw.Page} p @param {Find} f @param {{ id: string | null, index: number } | null} [want] @returns {Promise<boolean | { opened: { id: string | null, index: number } }>} */
async function find(p, f, want) {
  /** @param {[Find, { id: string | null, index: number } | null, { part: string, by: string, id?: string } | null]} args */
  const inPage = ([spec, sought, part]) => {
    const seen = (/** @type {Element} */ el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
    const wearing = () => {
      /** @type {Element[]} */
      let els = [];
      if (spec.how === "selector") {
        for (const s of spec.selectors || []) { try { els = els.concat([...globalThis.document.querySelectorAll(s)]); } catch { /* a selector the browser can't take */ } }
      } else if (spec.how === "animation") {   // (an @keyframes: the first element running it)
        els = [...globalThis.document.querySelectorAll("*")].filter((el) => globalThis.getComputedStyle(el).animationName.split(/,\s*/).includes(spec.name || ""));
      } else if (spec.how === "style") {
        const re = new RegExp(spec.pattern || "");
        els = [...globalThis.document.querySelectorAll("[style]")].filter((el) => re.test((el.getAttribute("style") || "").replace(/\s*([:;,])\s*/g, "$1")));
      }
      return els.find(seen);
    };
    globalThis.document.querySelectorAll("[data-style-sample]").forEach((x) => x.removeAttribute("data-style-sample"));
    if (spec.open && part) {   // ([style] opens: the part, what opens it, the attribute that names each opener)
      const pop = globalThis.document.querySelector(part.part);
      const btns = [...globalThis.document.querySelectorAll(part.by)].filter(seen);
      const idOf = (/** @type {Element} */ b) => (part.id ? b.getAttribute(part.id) : null);
      const tries = sought ? [btns.find((b) => part.id && idOf(b) === sought.id) || btns[sought.index]].filter((b) => b !== undefined) : btns;
      for (const b of tries) {
        b.click();   // (pinned open, as the app does it)
        if (pop && seen(pop) && (sought || wearing())) {
          pop.setAttribute("data-style-sample", "");
          return { opened: { id: idOf(b), index: btns.indexOf(b) } };
        }
      }
      globalThis.document.dispatchEvent(new globalThis.KeyboardEvent("keydown", { key: "Escape" }));   // (none shows it: shut again)
      return false;
    }
    const el = wearing();
    if (!el) return false;
    el.setAttribute("data-style-sample", "");
    return true;
  };
  return p.evaluate(inPage, [f, want || null, (f.open && PARTS[f.open]) || null]);
}
// What find opened, shut again: the next look is looked for, and photographed, on the page as it's drawn.
/** @param {Pw.Page} p */
async function shut(p) {
  await p.evaluate(() => globalThis.document.dispatchEvent(new globalThis.KeyboardEvent("keydown", { key: "Escape" })));
}

// What a still can't show by itself, put in front of the camera (callboard/style.py finder): the states a look's selector
// names, forced on the element they're on (the browser's forced pseudo-classes, a form control's own property), and
// for a look that moves, every animation and transition paused at the same point of its run (seek). force says whether
// each state found its element: a look whose state couldn't be put on isn't pictured in it (caught: false), and the
// review never takes the same pictures for "nothing changed".
const FORCED = ["hover", "focus", "focus-visible", "focus-within", "active"];
/** @type {WeakMap<Pw.Page, Pw.CDPSession>} */
const DEVTOOLS = new WeakMap();   // (each page's devtools session, opened the first time a state is forced on it)
/** @param {Pw.Page} p @param {Find} f @param {boolean} on @returns {Promise<boolean>} */
async function force(p, f, on) {
  if (!f.states || !f.states.length) return true;
  /** @type {{ ok: boolean, pseudo: string[] }} */
  const got = await p.evaluate((/** @type {[[string, string[]][], boolean]} */ [targets, toForce]) => {
    /** @typedef {"checked" | "disabled" | "indeterminate"} Prop */
    /** @type {Prop[]} */
    const PROPS = ["checked", "disabled", "indeterminate"];
    const el = globalThis.document.querySelector("[data-style-sample]");
    const marked = [...globalThis.document.querySelectorAll("[data-style-state]")];
    if (!toForce) {
      for (const t of marked) {
        for (const s of PROPS) if (t.hasAttribute("data-was-" + s)) { t[s] = t.getAttribute("data-was-" + s) === "1"; t.removeAttribute("data-was-" + s); }
        t.removeAttribute("data-style-state");
      }
      return { ok: true, pseudo: [] };
    }
    if (!el) return { ok: false, pseudo: [] };
    let ok = true;
    /** @type {Set<string>} */
    const pseudo = new Set();
    for (const [sel, states] of targets) {
      /** @type {Field | null} */
      let t;
      try {
        t = el.closest(sel);
        for (let s = /** @type {Field | null} */ (el.previousElementSibling); !t && s; s = /** @type {Field | null} */ (s.previousElementSibling)) if (s.matches(sel)) t = s;   // (a + or ~)
        t = t || el.querySelector(sel);
      } catch { t = null; }
      if (!t) { ok = false; continue; }
      t.setAttribute("data-style-state", "");
      for (const s of states) {
        const prop = PROPS.find((x) => x === s);
        if (prop) {
          if (!(prop in t)) { ok = false; continue; }
          t.setAttribute("data-was-" + prop, t[prop] ? "1" : "0");
          t[prop] = true;
        } else pseudo.add(s);
      }
    }
    return { ok, pseudo: [...pseudo] };
  }, /** @type {[[string, string[]][], boolean]} */ ([f.states, on]));
  let cdp = DEVTOOLS.get(p);
  if (!cdp) DEVTOOLS.set(p, cdp = await p.context().newCDPSession(p));
  await cdp.send("DOM.enable");
  await cdp.send("CSS.enable");
  const root = (await cdp.send("DOM.getDocument", { depth: -1 })).root.nodeId;
  const ids = (await cdp.send("DOM.querySelectorAll", { nodeId: root, selector: on ? "[data-style-state]" : "[data-style-forced]" })).nodeIds;
  for (const nodeId of ids) await cdp.send("CSS.forcePseudoState", { nodeId, forcedPseudoClasses: on ? got.pseudo.filter((s) => FORCED.includes(s)) : [] });
  await p.evaluate((/** @type {boolean} */ toForce) => {   // (which elements are forced, so they're let go of after)
    if (toForce) globalThis.document.querySelectorAll("[data-style-state]").forEach((t) => t.setAttribute("data-style-forced", ""));
    else globalThis.document.querySelectorAll("[data-style-forced]").forEach((t) => t.removeAttribute("data-style-forced"));
  }, on);
  await p.evaluate(() => new Promise((ok) => { globalThis.requestAnimationFrame(() => globalThis.requestAnimationFrame(ok)); }));   // (its styles, and any transition, begun)
  return got.ok;
}
// Every animation and transition on the page paused ``at`` (0 to 1) of its run (one round of one that repeats):
// how many there were, so a filmstrip of a look that moves nothing says it caught nothing.
/** @param {Pw.Page} p @param {number} at @returns {Promise<number>} */
async function seek(p, at) {
  return p.evaluate((/** @type {number} */ seekAt) => {
    const all = globalThis.document.getAnimations();
    for (const a of all) {
      a.pause();
      const t = a.effect ? a.effect.getComputedTiming() : null, delay = a.effect ? a.effect.getTiming().delay || 0 : 0;
      const run = t ? Number(t.activeDuration) : 0, d = t ? (isFinite(run) && run > 0 ? run : Number(t.duration) || 0) : 0;
      a.currentTime = delay + d * seekAt;
    }
    return all.length;
  }, at);
}

// A stylesheet's look (callboard/style.py: "css <selector>", "css <at-rule> | <selector>", "css @keyframes <name>") taken off
// the page (off) and put back: what the sample photographs once more without it, to see that the picture shows it at
// all. A look the picture doesn't change for — its element styled the same way by another rule — proves nothing by
// coming out the same Before and After, so it isn't "the same" (caught: false), and the maintainer judges it. Whether
// the rule was found.
/** @param {Pw.Page} p @param {string} look @param {boolean} off @returns {Promise<boolean>} */
async function rule(p, look, off) {
  return p.evaluate((/** @type {[string, boolean]} */ [theLook, turnedOff]) => {
    /** @type {{ __sampleOff?: Array<[CSSStyleRule, string] | [CSSStyleSheet | CSSGroupingRule, number, string]> }} */
    const win = /** @type {typeof globalThis & { __sampleOff?: Array<[CSSStyleRule, string] | [CSSStyleSheet | CSSGroupingRule, number, string]> }} */ (globalThis);
    const norm = (/** @type {unknown} */ s) => String(s || "").replace(/'/g, '"').replace(/\s*([,>+~])\s*/g, "$1").replace(/\s+/g, " ").trim();
    const body = theLook.slice(4), cut = body.lastIndexOf(" | ");
    const ctx = cut >= 0 ? norm(body.slice(0, cut)) : "", sel = norm(cut >= 0 ? body.slice(cut + 3) : body);
    const held = win.__sampleOff = win.__sampleOff || [];
    if (!turnedOff) {
      for (const x of held) if (x.length === 2) x[0].style.cssText = x[1];
      for (const x of held.slice().reverse()) if (x.length === 3) x[0].insertRule(x[2], x[1]);
      win.__sampleOff = [];
      return true;
    }
    let found = false;
    /** @param {CSSRuleList} rules @param {string} where @param {CSSStyleSheet | CSSGroupingRule} sheet */
    const walk = (rules, where, sheet) => {
      for (let i = rules.length - 1; i >= 0; i--) {
        const r = rules[i];
        if (r instanceof globalThis.CSSConditionRule) { walk(r.cssRules, norm("@" + (r instanceof globalThis.CSSMediaRule ? "media " : "supports ") + r.conditionText), r); continue; }
        if (sel.startsWith("@keyframes ") && r instanceof globalThis.CSSKeyframesRule && "@keyframes " + r.name === sel) {
          held.push([sheet, i, r.cssText]); sheet.deleteRule(i); found = true; continue;
        }
        if (r instanceof globalThis.CSSStyleRule && norm(r.selectorText) === sel && where === ctx) {
          held.push([r, r.style.cssText]); r.style.cssText = ""; found = true;
        }
      }
    };
    for (const s of globalThis.document.styleSheets) { try { walk(s.cssRules, "", s); } catch { /* another origin's sheet */ } }
    return found;
  }, [look, off]);
}

// The nearest thing round the look's element that the other side has too (still.js placed): so a side the element isn't
// on — a new rule's markup, which the Before doesn't have — is cropped round the same part of its page (the same
// setting, the same card), not at the same page coordinates, which show something else once the page is laid out
// again above it. Run in the page: "keys", from the marked element out, each ancestor's id and the words it starts
// with (each with which of the page's places for those words it is, of how many: a word said all over the page, "on",
// "GB", is used only where both sides have it as often); "mark", the element a key names, marked (data-style-anchor):
// whether there was one.
/** @typedef {{ id?: string, text?: string, index?: number, count?: number }} Key */
/** @param {["keys", null] | ["mark", Key]} args @returns {Key[] | boolean} */
function ANCHOR([mode, key]) {
  const doc = globalThis.document;
  const seen = (/** @type {Element} */ el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const line = (/** @type {HTMLElement} */ el) => (el.innerText || "").trim().split("\n")[0]?.trim() || "";
  const places = (/** @type {string} */ text) => {   // (the innermost elements that start with the words, in the page's order)
    const hits = [...doc.body.querySelectorAll("*")].filter((el) => (el.textContent || "").includes(text) && seen(el) && line(el) === text);
    return hits.filter((el) => !hits.some((o) => o !== el && el.contains(o)));
  };
  doc.querySelectorAll("[data-style-anchor]").forEach((x) => x.removeAttribute("data-style-anchor"));
  if (mode === "keys") {
    /** @type {Key[]} */
    const keys = [];
    for (let el = /** @type {HTMLElement | null} */ (doc.querySelector("[data-style-sample]")); el && el !== doc.body; el = el.parentElement) {
      if (el.id && !keys.some((k) => k.id === el.id)) keys.push({ id: el.id });
      const text = line(el);
      if (!text || text.length > 120 || keys.some((k) => k.text === text)) continue;
      const hits = places(text), index = hits.findIndex((h) => el.contains(h));
      if (index >= 0) keys.push({ text, index, count: hits.length });
    }
    return keys;
  }
  const el = key.id ? doc.getElementById(key.id) : (places(key.text || "").length === key.count ? places(key.text || "")[key.index || 0] : null);
  if (!el || !seen(el)) return false;
  el.setAttribute("data-style-anchor", "");
  return true;
}
// A look's element on one side and not the other: the nearest key (ANCHOR) found on both, marked on both; whether one was.
/** @param {Record<string, SideShot>} ss */
async function anchor(ss) {
  const on = SIDES.map((sd) => sideOf(ss, sd));
  const has = on.filter((s) => s.box), lack = on.filter((s) => !s.box), [one] = has, [other] = lack;
  if (!one || !other) return false;
  const keys = await one.p.evaluate(ANCHOR, /** @type {["keys", null]} */ (["keys", null]));
  for (const key of Array.isArray(keys) ? keys : []) {
    if (!(await other.p.evaluate(ANCHOR, /** @type {["mark", Key]} */ (["mark", key])))) continue;
    if (await one.p.evaluate(ANCHOR, /** @type {["mark", Key]} */ (["mark", key]))) {
      for (const s of lack) await frame(s.p, MAX_H - 2 * PAD, "data-style-anchor", "data-style-part");
      return true;
    }
  }
  for (const s of on) await s.p.evaluate(() => globalThis.document.querySelectorAll("[data-style-anchor]").forEach((x) => x.removeAttribute("data-style-anchor")));
  return false;
}
// (one side of a look being photographed: its page, where the look's element is on it, whether it's cropped round an anchor)
/** @typedef {{ p: Pw.Page, box: import("./still.js").Box | null, anchored?: boolean }} SideShot */
/** @param {Record<string, SideShot | null | undefined>} ss @param {string} sd @returns {SideShot} */
function sideOf(ss, sd) {
  const s = ss[sd];
  if (!s) throw new Error(`no ${sd} side`);   // (every side is opened before it's photographed)
  return s;
}

// The part of the page a look is pictured in (data-style-frame): the look's element with what it's part of round it — a
// dashed number circle with its row, a line between two steps with the steps, a word with its setting — not the element
// alone, which photographs as a thin strip of the page (a border, one line of words) with what's beside it cut off at the
// picture's edge. From the element out, the outermost part that still fits in one picture (fit: its height, at most),
// stopping at the first that's FRAME_H tall: a row, a card, a list of steps. An opened part (an info bubble: find) is
// pictured as it is, whole; the element's own box is always in the picture too (frame boxes both: box). ``from``, ``to``:
// another mark framed (the anchor of a side the look isn't on: anchor), as another.
const FRAME_H = 160;
/** @param {Pw.Page} p @param {number} fit @param {string} [from] @param {string} [to] */
async function frame(p, fit, from, to) {
  return p.evaluate((/** @type {[number, number, string, string]} */ [least, fitTo, fromAt, toAt]) => {
    const doc = globalThis.document;
    doc.querySelectorAll("[" + toAt + "]").forEach((x) => x.removeAttribute(toAt));
    const el = doc.querySelector("[" + fromAt + "]");
    if (!el) return false;
    let f = /** @type {HTMLElement} */ (el);
    for (let a = /** @type {HTMLElement | null} */ (el); a && a !== doc.body && a !== doc.documentElement; a = a.parentElement) {
      const r = a.getBoundingClientRect();
      if (r.height > fitTo) break;
      if (!r.width || !r.height) continue;   // (display: contents, drawn by its children)
      f = a;
      if (r.height >= least) break;
    }
    f.setAttribute(toAt, "");
    return true;
  }, [FRAME_H, fit, from || "data-style-sample", to || "data-style-frame"]);
}

// Where the marked element is on the page (page coordinates), or null (``mark``: another mark, data-style-anchor). The
// look's own mark is given with its frame (frame): the box round both; another, with the frame ``framed`` names.
/** @param {Pw.Page} p @param {string} [mark] @param {string} [framed] @returns {Promise<import("./still.js").Box | null>} */
async function box(p, mark, framed) {
  return p.evaluate((/** @type {[string, string | null]} */ [markSel, inFrame]) => {
    const doc = globalThis.document;
    const el = doc.querySelector("[" + markSel + "]");
    if (!el) return null;
    const rect = (/** @type {Element} */ e) => { const r = e.getBoundingClientRect(); return r.width && r.height ? { x: r.left + globalThis.scrollX, y: r.top + globalThis.scrollY, w: r.width, h: r.height } : null; };
    const b = rect(el), f = inFrame ? doc.querySelector("[" + inFrame + "]") : null, fb = f && f !== el ? rect(f) : null;
    if (!b || !fb) return b;
    const x = Math.min(b.x, fb.x), y = Math.min(b.y, fb.y);
    return { x, y, w: Math.max(b.x + b.w, fb.x + fb.w) - x, h: Math.max(b.y + b.h, fb.y + fb.h) - y };
  }, [mark || "data-style-sample", mark ? framed || null : "data-style-frame"]);
}

// A crop of the same size on every side, round the look's element (and its frame) on each side at the same spot in the picture
// (still.js crops), wherever the page has it: a page taller above it on one side (a chart drawn without the new rule's
// styles) doesn't slide the element out of that side's picture. A side the element isn't on is cropped where the other
// side has it — round the nearest thing round it that both sides have (anchor), else that spot of the page then, for what
// was there. Never narrower than MIN_W, shorter than MIN_H (a thin row: a strip of the page) nor taller than MAX_H (CSS
// pixels), so a tall, thin element (a vine down the page's edge) comes with the page beside it, not stretched into a
// strip. The element is measured again after the pictures: if it moved (the page laid itself out again while it was
// photographed), they're taken again where it is now, and if it still won't hold still, or a page's edge kept a crop
// from lining up on it, the pair says so (aligned: false), and the review page warns that it isn't a fair comparison.
const MIN_W = 640, MIN_H = 240, MAX_H = 600, PAD = 24;
/** @param {Record<string, SideShot>} sides @param {(side: string) => string} file @param {Record<string, unknown> | null} [shot] @returns {Promise<Shot>} */
async function shoot(sides, file, shot) {
  const measure = async () => {
    /** @type {Record<string, import("./still.js").Side>} */
    const at = {};
    for (const [side, s] of Object.entries(sides)) {
      const size = await s.p.evaluate(() => ({ w: globalThis.document.documentElement.scrollWidth, h: globalThis.document.documentElement.scrollHeight }));
      const one = at[side] = { box: s.box ? await box(s.p) : null, anchor: s.anchored ? await box(s.p, "data-style-anchor") : null, size, part: /** @type {import("./still.js").Box | null} */ (null) };
      if (s.anchored && !s.box) one.part = await box(s.p, "data-style-anchor", "data-style-part");   // (the part of the page its anchor is in: frame)
    }
    return at;
  };
  const moved = (/** @type {Record<string, unknown>} */ a, /** @type {Record<string, unknown>} */ b) => Object.keys(a).some((k) => JSON.stringify(a[k]) !== JSON.stringify(b[k]));
  let at = await measure();
  /** @type {Shot} */
  let out = {};
  for (let tries = 0; tries < 2; tries++) {
    const c = crops(at, { minW: MIN_W, minH: MIN_H, maxH: MAX_H, pad: PAD });
    if (!c) return {};
    out = { clip: null, aligned: c.aligned, clips: c.clips, ...(c.placed ? { placed: c.placed } : {}) };
    for (const side of Object.keys(sides)) {
      const clip = c.clips[side];
      out.clip = out.clip || clip;   // (where on the page it is: callboard/style.py puts crops of one spot on one card)
      const which = side === "before" ? "before" : "after";
      try { await sideOf(sides, side).p.screenshot({ ...SHOT, ...(shot || {}), path: path.join(OUT, file(side)), clip, fullPage: true, timeout: 15000 }); out[which] = file(side); }
      catch { out[which] = null; }   // (it couldn't draw)
    }
    const now = await measure();
    if (!moved(at, now)) return out;
    at = now;
    out.aligned = false;   // (kept if the second try moves too)
  }
  return out;
}

// Before and After pixel for pixel: the same (no pixel off), or not, with a picture of the After that marks what's
// different (the rest faded), a box round each area of it (so a few pixels off in a whole page are found), and how
// many pixels differ in how many areas.
// (judge: the page every comparison is drawn on, opened first thing, before any comparing)
let judge = /** @type {Pw.Page | null} */ (null);
/** @param {string | null} before @param {string | null} after @param {string} diffFile @returns {Promise<{ same: boolean, diff?: string, px?: number, areas?: number }>} */
async function compare(before, after, diffFile) {
  if (!before || !after) return { same: false };
  const a = fs.readFileSync(path.join(OUT, before)), b = fs.readFileSync(path.join(OUT, after));
  if (a.equals(b)) return { same: true };
  if (!judge) throw new Error("no page to compare on");
  /** @type {{ same: true } | { same: false, png: string, px: number, areas: number }} */
  const r = await judge.evaluate(async (/** @type {[string, string]} */ [srcA, srcB]) => {
    const load = (/** @type {string} */ src) => new Promise(/** @param {(i: HTMLImageElement) => void} ok @param {OnErrorEventHandler} no */ (ok, no) => { const i = new globalThis.Image(); i.onload = () => ok(i); i.onerror = no; i.src = src; });
    const [ia, ib] = await Promise.all([load(srcA), load(srcB)]);
    const w = Math.max(ia.width, ib.width), h = Math.max(ia.height, ib.height);
    const pen = (/** @type {HTMLCanvasElement} */ c) => { const g = c.getContext("2d"); if (!g) throw new Error("no 2D canvas here"); return g; };
    const px = (/** @type {HTMLImageElement} */ img) => { const c = globalThis.document.createElement("canvas"); c.width = w; c.height = h; const g = pen(c); g.drawImage(img, 0, 0); return g.getImageData(0, 0, w, h); };
    const da = px(ia), db = px(ib), out = new globalThis.ImageData(w, h);
    let off = 0;
    for (let i = 0; i < da.data.length; i += 4) {
      const at = (/** @type {Uint8ClampedArray} */ d, /** @type {number} */ k) => d[k] || 0;
      const d = Math.abs(at(da.data, i) - at(db.data, i)) + Math.abs(at(da.data, i + 1) - at(db.data, i + 1)) + Math.abs(at(da.data, i + 2) - at(db.data, i + 2)) + Math.abs(at(da.data, i + 3) - at(db.data, i + 3));
      if (d > 0) { off++; out.data.set([230, 20, 60, 255], i); }
      else { const v = 255 - (255 - (at(db.data, i) + at(db.data, i + 1) + at(db.data, i + 2)) / 3) * 0.25; out.data.set([v, v, v, 255], i); }
    }
    if (!off && ia.width === ib.width && ia.height === ib.height) return { same: true };
    // the areas: cells of CELL px with a pixel off, those touching taken together
    const CELL = 24, cw = Math.ceil(w / CELL), ch = Math.ceil(h / CELL), cells = new Uint8Array(cw * ch);
    for (let i = 0; i < da.data.length; i += 4) {
      if (out.data[i] === 230 && out.data[i + 1] === 20) { const p = i / 4; cells[Math.floor(Math.floor(p / w) / CELL) * cw + Math.floor((p % w) / CELL)] = 1; }
    }
    const boxes = [];
    for (let k = 0; k < cells.length; k++) {
      if (cells[k] !== 1) continue;
      let x0 = cw, y0 = ch, x1 = 0, y1 = 0;
      const todo = [k];
      cells[k] = 2;
      while (todo.length) {
        const q = /** @type {number} */ (todo.pop()), x = q % cw, y = Math.floor(q / cw);
        x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y);
        for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
          const nx = x + dx, ny = y + dy, n = ny * cw + nx;
          if (nx >= 0 && ny >= 0 && nx < cw && ny < ch && cells[n] === 1) { cells[n] = 2; todo.push(n); }
        }
      }
      boxes.push({ x: x0 * CELL, y: y0 * CELL, w: (x1 - x0 + 1) * CELL, h: (y1 - y0 + 1) * CELL });
    }
    const c = globalThis.document.createElement("canvas"); c.width = w; c.height = h;
    const g = pen(c);
    g.putImageData(out, 0, 0);
    g.strokeStyle = "#0a5adc"; g.lineWidth = 4;
    for (const bx of boxes) g.strokeRect(bx.x - 6, bx.y - 6, bx.w + 12, bx.h + 12);
    return { same: false, png: c.toDataURL("image/png").split(",")[1] || "", px: off, areas: boxes.length };
  }, ["data:image/png;base64," + a.toString("base64"), "data:image/png;base64," + b.toString("base64")]);
  if (r.same) return { same: true };
  fs.writeFileSync(path.join(OUT, diffFile), Buffer.from(r.png, "base64"));
  return { same: false, diff: diffFile, px: r.px, areas: r.areas };
}

// A shipped image (theatre.svg and the like) as it draws, Before and After, at 2x on a plain card.
/** @param {Pw.Browser} browser @param {string | null | undefined} file @param {string} out */
async function drawFile(browser, file, out) {
  if (!file) return null;
  const p = await browser.newPage({ viewport: { width: 200, height: 200 }, deviceScaleFactor: 2 });
  const ext = path.extname(file).slice(1);
  const mime = /** @type {Record<string, string>} */ ({ svg: "image/svg+xml", ico: "image/x-icon", jpg: "image/jpeg" })[ext] || "image/" + ext;
  await p.setContent(`<body style="margin:0;display:grid;place-items:center;height:100vh;background:#fff"><img style="max-width:160px;max-height:160px" src="data:${mime};base64,${fs.readFileSync(file).toString("base64")}"></body>`);
  await p.waitForTimeout(100);
  await p.screenshot({ ...SHOT, path: path.join(OUT, out) });
  await p.close();
  return out;
}

// Several pages at once, in one browser (a context each), from one queue: the task with the lowest rank first (of
// those ranked alike, the first queued), and a task can queue more (a page looked through: its pictures). The sample
// is the same however they're shared out: each task keeps its result in its own place.
const WORKERS = Math.max(1, Math.min(8, os.cpus().length));
/** @typedef {{ rank: number, seq: number, fn: (job: Job) => Promise<void>, lost: (why: string, job: Job) => void, limit: number }} Task */
/** @type {Task[]} */
const tasks = [];
/** @type {Array<(v?: unknown) => void>} */
const idle = [];   // (workers waiting for a task to be queued, or for the last to finish)
let busy = 0, seq = 0, failed = /** @type {unknown} */ (null);   // (busy: the workers on a task now — said with each page done, for the bar's "5/8 workers")
const wake = () => { for (let w = idle.shift(); w; w = idle.shift()) w(); };
// A task that throws, or takes longer than its limit (TASK, for each look it photographs), is given up: its contexts
// closed, lost(why) says so in its place (its pictures: "couldn't be photographed", at which step), and the queue goes
// on to the next — one page that hangs never holds up the sample. (job.dead: given up — what it does after, if
// anything, isn't kept.)
/** @param {number} rank @param {(job: Job) => Promise<void>} fn @param {(why: string, job: Job) => void} lost @param {number} [looks] */
function queue(rank, fn, lost, looks) { tasks.push({ rank, seq: seq++, fn, lost, limit: TASK * Math.max(1, looks || 1) }); wake(); }
async function drained() {
  const worker = async () => {
    for (;;) {
      if (failed) throw failed;
      if (!tasks.length) {
        if (!busy) { wake(); return; }
        await new Promise((ok) => { idle.push(ok); });
        continue;
      }
      tasks.sort((a, b) => a.rank - b.rank || a.seq - b.seq);
      const t = /** @type {Task} */ (tasks.shift());   // (there's one: tasks.length, above)
      /** @type {Job} */
      const job = { ctxs: new Set(), step: "starting", side: "", dead: false };
      /** @type {ReturnType<typeof setTimeout> | undefined} */
      let timer;
      busy++;
      try {
        await Promise.race([t.fn(job), new Promise((_, no) => { timer = setTimeout(() => no(new Error(`it didn't finish within ${Math.round(t.limit / 1000)} s`)), t.limit); })]);
      } catch (e) {
        job.dead = true;
        await Promise.all([...job.ctxs].map((c) => c.close().catch(() => {})));   // (bounded: STEP)
        try { t.lost(why(e) + " (" + job.step + ")", job); } catch (e2) { failed = failed || e2; }
      } finally { clearTimeout(timer); busy--; wake(); }
    }
  };
  await Promise.all(Array.from({ length: WORKERS }, worker));
  if (failed) throw failed;
}

(async () => {
  const browser = bounded(await chromium.launch());
  BROWSER = typeof browser.version === "function" ? String(browser.version()) : "";
  judge = await browser.newPage();
  const all = plan.items;
  const looks = plan.looks;
  const planPages = plan.pages;
  const items = all.filter((i) => i.find.how === "selector" || i.find.how === "style");
  const images = all.filter((i) => i.find.how === "image");
  const pages = all.some((i) => i.find.how === "pages");
  const first = /** @type {Look} */ (looks.find((l) => l.theme + "/" + l.mode === plan.first) || looks[0]);
  // Where each look is: the first page (in the first theme: plan.first) that draws it, after (or, for a look that's gone, before).
  /** @type {Record<string, string>} */
  const where = {};
  /** @type {string[]} */
  const sides = [...new Set(items.map((i) => i.side))];
  let total = (items.length ? plan.pages.length * sides.length : 0) + (pages ? plan.fixed.length * plan.looks.length : 0);
  say({ total: total, workers: WORKERS });
  // Each look's pictures as soon as all of them are taken: {"partial": {"shots", "done"}} says the looks done so far
  // (review shows them while the rest are photographed), the last {"shots"} all of them — the same, in the same order,
  // however the pages were shared out (assemble: from the tasks' results, in the order they were asked for).
  let comparing = /** @type {Promise<unknown>} */ (Promise.resolve());   // (one comparison at a time on the one judging page, as one after another)
  /** @param {string | null} before @param {string | null} after @param {string} diffFile */
  const compared = (before, after, diffFile) => {
    const c = comparing.then(() => compare(before, after, diffFile));
    comparing = c.catch(() => {});
    return c;
  };
  /** @param {string} label @param {string | null} before @param {string | null} after @param {string} tag @param {unknown} [clip] @param {boolean} [aligned]
   * @param {boolean} [caught] @param {Record<string, string> | null} [sideFailed] @param {string[]} [placed] */
  const pair = async (label, before, after, tag, clip, aligned, caught, sideFailed, placed) => {
    // (a side that didn't finish drawing: not compared, and never "the same" — the capture failed, not the look)
    /** @type {{ same: boolean, diff?: string, px?: number, areas?: number }} */
    const c = sideFailed ? { same: false } : await compared(before, after, tag + "-diff.png");
    return { label, before, after, same: c.same, diff: c.diff || null, px: c.px || 0, areas: c.areas || 0, clip: clip || null,
      ...(aligned === false ? { aligned: false } : {}), ...(caught === false ? { caught: false } : {}), ...(sideFailed ? { failed: sideFailed } : {}),
      ...(placed ? { placed } : {}) };
  };
  /** @type {Set<number>} */
  const done = new Set();
  /** @type {Array<{ im: Item, pair: Pair | null } | undefined>} */
  const drawn = new Array(images.length);
  /** @type {Array<{ look: Look, got: Taken[] } | null>} */
  const shot = [];
  /** @type {Array<{ look: Look, pg: string, after: string | null, pair: Omit<Pair, "label" | "after"> } | null>} */
  const fixed = [];
  /** @param {Set<number>} only */
  function assemble(only) {
    /** @type {Record<string, unknown[]>} */
    const shots = {};
    const add = (/** @type {number} */ id, /** @type {unknown} */ p) => { if (only.has(id)) (shots[id] = shots[id] || []).push(p); };
    for (const d of drawn) if (d && d.pair) add(d.im.id, d.pair);
    // (in the order of before: look by look, its pages in turn)
    for (const look of looks) {
      for (const x of shot) if (x && x.look === look) for (const g of x.got) if (g.pair) add(g.it.id, g.pair);
      for (const x of fixed) {
        if (!x || x.look !== look) continue;
        for (const it of all) {
          if (it.find.how !== "pages") continue;
          const m = /^theme (\w+)(?:\/(\w+))? /.exec(it.look);   // a theme's look: only in that theme (and mode)
          if (m && m[1] !== "font" && (m[1] !== look.theme || (m[2] && m[2] !== look.mode))) continue;
          const b = x.pair;
          add(it.id, { label: lookName(look) + " · /" + x.pg, before: b.before, after: x.after, same: b.same, diff: b.diff, px: b.px, areas: b.areas,
            ...(b.failed ? { failed: b.failed } : {}) });
        }
      }
    }
    return shots;
  }
  let told = -1;
  const tell = () => { if (done.size !== told) { told = done.size; say({ partial: { shots: assemble(done), done: [...done] } }); } };
  tell();
  // One queue for all of it, the most wanted first (queue): the files; then each page found, and photographed in all
  // four looks as soon as it and the pages before it have been looked through — so the first change shows within
  // seconds, while the rest are still being looked for; the whole pages last. A change is shown once every look of
  // its page is taken: those on one page that changed the same spot are one change on the review page (callboard/style.py
  // one_spot), so none is drawn again as another arrives. However they're shared out, the pictures come out the same,
  // in the same order (assemble).
  images.forEach((im, i) => {
    const label = "the file " + (im.find.path || "") + (im.find.instead ? " (Before: " + im.find.instead + ", which it stands in for)" : "");
    queue(-1, async (job) => {
      const tag = "look" + im.id + "-file";
      job.step = "drawing the file";
      const files = im.find.files || { before: null, after: null };
      const before = await drawFile(browser, files.before, tag + "-before.png"), after = await drawFile(browser, files.after, tag + "-after.png");
      job.step = "comparing its pictures";
      const got = before || after ? await pair(label, before, after, tag) : null;
      if (job.dead) return;
      drawn[i] = { im, pair: got };
      done.add(im.id);
      tell();
    }, (e) => {
      drawn[i] = { im, pair: { label, before: null, after: null, same: false, error: e } };
      done.add(im.id);
      tell();
    });
  });
  // Where each look is: the first page (in the first theme: plan.first) that draws it, after (or, for a look that's gone, before) —
  // known for a page once it and every page before it have been looked through (settled)
  /** @type {Array<Record<string, number[]>>} */
  const found = planPages.map(() => ({}));
  /** @type {Record<string, number>} */
  const waiting = {};   // (found: each page's looks, by side; waiting: its pictures still to take)
  let settled = 0;
  const drain = () => {
    for (let now = found[settled]; settled < planPages.length && now && sides.every((sd) => now && now[sd]); now = found[settled]) {
      const pg = /** @type {string} */ (planPages[settled]);
      /** @type {Record<string, Item[]>} */
      const groups = {};
      for (const sd of sides) for (const id of now[sd] || []) if (!(id in where)) where[id] = pg;
      for (const it of items) {
        if (where[it.id] !== pg) continue;
        const key = pg + " " + (it.find.width || 1280) + " " + JSON.stringify(it.find.media || null);   // (one per width and media)
        (groups[key] = groups[key] || []).push(it);
      }
      for (const [key, list] of Object.entries(groups)) for (const look of looks) shootPage(settled, pg, key, list, look);
      if (Object.keys(groups).length) { total += Object.keys(groups).length * looks.length; say({ total: total, more: true }); }
      settled++;
    }
    if (settled === planPages.length) {   // (every page looked through: the looks on none of them, judged by their code)
      for (const it of items) if (!(it.id in where)) done.add(it.id);
      tell();
    }
  };
  /** @param {number} at @param {string} pg @param {string} key @param {Item[]} list @param {Look} look */
  function shootPage(at, pg, key, list, look) {
    const tag = look.theme + "-" + look.mode;
    waiting[pg] = (waiting[pg] || 0) + 1;
    const n = shot.length;
    shot.push(null);
    // (its pictures in place, and the looks done once every look of the page is: as taken, or as given up)
    /** @param {Taken[]} got */
    const finish = (got) => {
      shot[n] = { look, got };
      waiting[pg] = (waiting[pg] || 1) - 1;
      if (!waiting[pg]) {
        for (const x of got) done.add(x.it.id);
        for (const it of items) if (where[it.id] === pg) done.add(it.id);
        tell();
      }
    };
    queue(at, async (job) => {
      const [, width, ...rest] = key.split(" ");
      /** @type {unknown} */
      const said = JSON.parse(rest.join(" "));
      const media = /** @type {Record<string, unknown> | null} */ (said);
      /** @type {Record<string, Opened>} */
      const open_ = {};
      /** @type {Taken[]} */
      const got = [];
      // (a look that can't be photographed — its page didn't open, or something on it threw — is said on that look alone,
      // error: why; every other look goes on: the sample isn't lost for one)
      let lookFailed = /** @type {Record<string, string> | null} */ (null);
      try {
        for (const side of SIDES) open_[side] = await open(browser, look, pg, Number(width), side, media, job);
        lookFailed = failures(open_);
      } catch (e) {
        for (const it of list) got.push({ it, pg, g: {}, label: "", part: "", error: "the page didn't open: " + why(e) });
      }
      // (pictures kept from a sample before, taken of this page as it opened just now: used as they are — pageKey)
      job.step = "looking for its pictures kept from before";
      const pk = CACHE && !got.length && !lookFailed ? await pageKey(open_, look, pg, key) : null;
      /** @type {Map<Item, Taken[]>} */
      const hits = new Map();
      if (pk) for (const it of list) { const e = keptBefore(pk.key, it); if (e) hits.set(it, e.map((x) => ({ it, pg, g: {}, ...x, restored: true }))); }
      /** @param {Item} it @param {Pw.Page} p @param {Shot} g @param {string} named @param {Record<string, unknown> | null} opts @param {number | null} frameAt */
      async function showsIt(it, p, g, named, opts, frameAt) {   // a stylesheet's look: photographed again without it; the same picture means this spot doesn't show it (false; null: its rule not found to take off)
        if (!(await rule(p, it.look, true))) return null;   // (its rule not found on the page to take off: nothing proves the picture shows it)
        if (frameAt !== null) await seek(p, frameAt);
        const bare = "look" + it.id + "-" + named + "-bare.png";
        let took = true;   // (the same crop as the After's, so the two line up pixel for pixel)
        try { await p.screenshot({ ...SHOT, ...(opts || {}), path: path.join(OUT, bare), clip: (g.clips || {}).after, fullPage: true, timeout: 15000 }); }
        catch { took = false; }
        await rule(p, it.look, false);
        if (frameAt !== null) await seek(p, frameAt);
        const shows = !took || !(await compared(g.after || null, bare, bare.replace(".png", "-diff.png"))).same;
        for (const f of [bare, bare.replace(".png", "-diff.png")]) fs.rmSync(path.join(OUT, f), { force: true });
        return shows;
      }
      // (each of its looks: photographed on both sides, then said)
      /** @param {Item} it */
      async function shootItem(it) {
        job.step = "photographing " + it.look + " on " + pageName(pg);
        try {
          // (each side in SIDES' order, whichever is photographed first: shoot crops them in that order)
          /** @type {Record<string, SideShot | null>} */
          const ss = Object.fromEntries(SIDES.map((sd) => [sd, null]));
          let caught = true, opened = /** @type {{ id: string | null, index: number } | null} */ (null);
          // (its own side first: a part it opened there — an info bubble's ⓘ — is opened on the other side too)
          for (const side of [it.side, ...SIDES.filter((sd) => sd !== it.side)].filter((sd) => SIDES.includes(sd))) {
            const p = /** @type {Opened} */ (open_[side]).p;
            const there = await find(p, it.find, opened);
            opened = opened || (typeof there === "object" ? there.opened : null);
            if (there && !(await force(p, it.find, true))) caught = false;   // (its states: on where it's drawn)
            if (there === true) await frame(p, MAX_H - 2 * PAD);   // (the part it's in, pictured with it)
            ss[side] = { p, box: there ? await box(p) : null };
          }
          const sided = /** @type {Record<string, SideShot>} */ (ss);   // (every side, photographed: above)
          if (!opened && await anchor(sided)) for (const side of SIDES) sideOf(sided, side).anchored = true;   // (a side it isn't on: cropped round the same part of the page)
          const states = (it.find.states || []).map((t) => t[1].join("+")).join(", ");
          /** @type {Array<number | null>} */
          const frames = it.find.frames || [null];
          for (const frameAt of frames) {
            let moving = 0;
            if (frameAt !== null) for (const side of SIDES) moving += await seek(sideOf(sided, side).p, frameAt);
            const part = (frameAt === null ? "" : "-f" + Math.round(frameAt * 100)) + (states ? "-state" : "");
            const opts = frameAt === null ? null : { animations: "allow" };   // (a filmstrip's frame: everything paused just there, by seek)
            const g = await shoot(sided, (/** @type {string} */ side) => "look" + it.id + "-" + tag + part + "-" + side + ".png", opts);
            const label = (states ? " · " + states : "") + (frameAt === null ? "" : " · " + Math.round(frameAt * 100) + "% through");
            const after = sided.after;
            const shows = !(it.look.startsWith("css ") && g.after && after && after.box) || await showsIt(it, after.p, g, tag + part, opts, frameAt);
            got.push({ it, pg, g, label, part, caught: caught && !!shows && (frameAt === null || moving > 0), shows });
          }
          for (const side of SIDES) await force(sideOf(sided, side).p, it.find, false);
          if (opened) for (const side of SIDES) await shut(sideOf(sided, side).p);
        } catch (e) {
          for (let k = got.length - 1; k >= 0; k--) if ((/** @type {Taken} */ (got[k])).it === it) got.splice(k, 1);   // (none of its pictures: half a look isn't fair)
          got.push({ it, pg, g: {}, label: "", part: "", error: why(e) });
        }
      }
      for (const it of got.length ? [] : list) if (!hits.has(it)) await shootItem(it);
      const fresh = !!pk && !loadedMore(open_, pk.counts);   // (nothing more loaded since its key was taken: keepable)
      for (const side of SIDES) { const o = open_[side]; if (o) await o.ctx.close().catch(() => {}); }
      if (job.dead) return;
      job.step = "comparing its pictures";
      say({ page: lookName(look) + ": " + pg, busy: busy });
      for (const x of got) {
        if (x.restored) continue;
        x.pair = x.error ? { label: lookName(look) + " · " + pageName(pg), before: null, after: null, same: false, error: x.error } : x.g.before || x.g.after ? await pair(lookName(look) + " · " + pageName(pg) + x.label, x.g.before || null, x.g.after || null, "look" + x.it.id + "-" + tag + x.part, x.g.clip, x.g.aligned, x.caught, lookFailed, x.g.placed) : null;
        // (its rule taken off, the After drew the same: on this page it's drawn, but another rule wins over it here —
        // said on its card, so a rule that changes nothing isn't taken for one that's simply not on the page)
        if (x.pair && x.shows === false) x.pair.unseen = true;
      }
      if (pk && fresh) for (const it of list) if (!hits.has(it)) keep(pk.key, it, got.filter((x) => x.it === it));
      for (const [, entries] of hits) got.push(...entries);
      got.sort((a, b) => list.indexOf(a.it) - list.indexOf(b.it));   // (in the order asked for, kept or taken: the same sample either way)
      say({ kept: hits.size, taken: list.length - hits.size });
      if (!job.dead) finish(got);
    }, (e) => {   // (given up: each of its looks says why, on its own card)
      say({ page: lookName(look) + ": " + pg, busy: busy });
      finish(list.map((it) => ({ it, pg, g: {}, label: "", part: "", pair: { label: lookName(look) + " · " + pageName(pg), before: null, after: null, same: false, error: e } })));
    }, list.length);
  }
  if (!items.length) drain();
  for (const side of sides) {
    // (a page that couldn't be looked through, there: none of the looks found on it, so the pages after it go on)
    /** @param {number} at @param {number[]} ids */
    const looked = (at, ids) => {
      say({ page: "finding the looks: " + planPages[at] + (side === "before" ? " (before)" : ""), busy: busy });
      /** @type {Record<string, number[]>} */ (found[at])[side] = ids;   // (one for each page)
      drain();
    };
    planPages.forEach((pg, at) => queue(at + 0.5, async (job) => {
      const { ctx, p } = await open(browser, first, pg, 1280, side, null, job);
      job.step = "finding the looks on " + pageName(pg) + ", " + sideName(side);
      /** @type {number[]} */
      const ids = [];
      for (const it of items) {
        if (it.side !== side) continue;
        const there = await find(p, it.find);
        if (there) ids.push(it.id);
        if (typeof there === "object") await shut(p);
      }
      await ctx.close().catch(() => {});
      if (!job.dead) looked(at, ids);
    }, () => looked(at, [])));
  }
  // Each look seen on whole pages: the page Before (the approved app, whole) and After, once for all of them.
  for (const look of looks) {
    const tag = look.theme + "-" + look.mode;
    if (!pages) continue;
    for (const pg of plan.fixed) {
      const n = fixed.length;
      fixed.push(null);
      const file = (/** @type {string} */ side) => "page-" + pg + "-" + tag + "-" + side + ".png";
      // (one side's whole page: its picture, or null and why — a page that didn't open is a capture that failed)
      /** @param {Job} job @param {string} side @returns {Promise<{ at: string | null, failed: string }>} */
      const whole = async (job, side) => {
        let o;
        try { o = await open(browser, look, pg, 1280, side, null, job); }
        catch (e) { return { at: null, failed: sideName(side) + ": the page didn't open: " + why(e) }; }
        job.step = "photographing " + pageName(pg) + ", " + sideName(side);
        const name = file(side);
        let at = /** @type {string | null} */ (name);
        try { await o.p.screenshot({ ...SHOT, path: path.join(OUT, name), timeout: 15000 }); } catch { at = null; }   // (it couldn't draw)
        await o.ctx.close().catch(() => {});
        return { at, failed: o.failed };
      };
      queue(Infinity, async (job) => {
        const after = await whole(job, "after");
        /** @type {Omit<Pair, "label" | "after">} */
        let fixedPair;
        if (!plan.before) fixedPair = { before: null, same: false, diff: null, ...(after.failed ? { failed: { after: after.failed } } : {}) };
        else {
          const before = await whole(job, "before");
          const bad = failures({ before: { failed: before.failed }, after: { failed: after.failed } });
          job.step = "comparing its pictures";
          /** @type {{ same: boolean, diff?: string, px?: number, areas?: number }} */
          const c = bad ? { same: false } : await compared(before.at, after.at, file("diff"));
          fixedPair = { before: before.at, same: c.same, diff: c.diff || null, px: c.px || 0, areas: c.areas || 0, ...(bad ? { failed: bad } : {}) };
        }
        if (job.dead) return;
        say({ page: lookName(look) + ": " + pg, busy: busy });
        fixed[n] = { look, pg, after: after.at, pair: fixedPair };
      }, (e, job) => {   // (given up: the page's pictures say why, as a capture that failed)
        say({ page: lookName(look) + ": " + pg, busy: busy });
        const side = job.side || "after";
        fixed[n] = { look, pg, after: null, pair: { before: null, same: false, diff: null, failed: { [side]: sideName(side) + ": " + e } } };
      });
    }
  }
  await drained();
  for (const it of all) if (it.find.how === "pages") done.add(it.id);   // (seen on every fixed page: once they're all taken)
  tell();
  await browser.close();
  say({ shots: assemble(new Set(all.map((it) => it.id))) });
})().catch((/** @type {unknown} */ e) => { console.error(e instanceof Error && e.stack || e); process.exit(1); });
