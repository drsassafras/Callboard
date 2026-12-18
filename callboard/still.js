// What makes a picture of the app the same every time the same look is photographed: the dev tools that take them
// (callboard/style-sample.js, a project's own screenshots) all do it through here, so none of them catches the page moving, or the data
// it draws changing underneath it.
//
//   SHOT            the options for every screenshot: no motion (Playwright's animations "disabled": a running animation,
//                   a comet round a busy button and the like, is put back to its start, one that ends is taken to its end,
//                   and a transition the same), and no text caret blinking in a field
//   frozen(answers, change?) a route handler for the app's own data (GET under dataAt's path, /api/ where none is said): the first answer to each request is kept in
//                   `answers` (a Map shared by every page of a run) and every later page is given that same answer, so
//                   two pictures taken seconds apart draw the same data (a poll finishing, "just now", a light turning
//                   green in between would otherwise read as a change in the look); change(url, answer), if given,
//                   returns the answer this page is given instead (a copy: the kept one is every other page's)
//   fontsFirst(ctx) the page asks for its data only once every font it declares has loaded (an init script, on a context
//                   or a page): with font-display swap, what the page draws first is measured in the fallback font, and a
//                   comet round a badge (app.js comets) or a bar fitted to its text keeps that size until the next redraw;
//                   whether the fonts won that race changed the picture from one shot to the next
//   settle(page)    waits for the page's fonts and the frames after them, before it's photographed
//   watch(ctx)      hears, from the moment each page of the context opens, what its security policy blocks (a
//                   script, a style, HTML handed to the page outside a Trusted Types policy), and the errors its scripts
//                   throw (a script cut short, that never runs to the page's first draw): unfinished() reads them
//   unfinished(page, words)  why the page isn't drawn as the app draws it, or "" when it is: something its security
//                   policy blocked (watch), or an element that says only one of ``words`` — the page's own placeholder
//                   ("Loading…", "Can't reach the service") — still showing, and then the first error a script of it
//                   threw (watch), the likely why. A picture of that isn't of the look: the tools take it again, and
//                   say the capture failed rather than call what differs a change
//   crops(sides)    where to crop one element on each side of a comparison: the same size everywhere, and each side's
//                   crop round that side's own element at the same spot in the picture, so a page that's taller or
//                   shorter above it on one side doesn't slide the element out of that side's picture (Before and After
//                   would then show two different parts of the page, and the whole crop reads as changed); a side
//                   the element isn't on, round the same part of its page (placed: by an anchor both sides have)
//
// Needs Playwright, as the tools that use it do (npm ci --prefix dev && npx --prefix dev playwright install chromium).
// Node runs this (its globals); what a function given to the page reads is the page's, through globalThis.
"use strict";

const SHOT = Object.freeze({ animations: "disabled", caret: "hide" });

// Whether a request is for the app's data, which frozen() keeps: a GET under the data's path (a POST changes something: it's sent).
let DATA = "/api/";   // (where the app serves its data: dataAt, [style] demo_data)
/** @param {string} [prefix] */
function dataAt(prefix) { if (prefix) DATA = prefix; }
// (req, route, page, ctx: Playwright's, whose types aren't fetched with TypeScript: read as they come)
/** @param {any} req */
function isData(req) {
  return req.method() === "GET" && ofData(req);
}
// Whether a request is to the app's data server at all, whatever its method: a page's POST there (a scan started, a
// setting sent) goes to the one demo whose data every picture is given, never to another side's own.
/** @param {any} req */
function ofData(req) {
  return new URL(req.url()).pathname.startsWith(DATA);
}

/** @typedef {{ status: number, headers: Record<string, string>, body: Buffer }} Answer */
/** @param {Map<string, Promise<Answer | null>>} answers @param {(key: string, got: Answer) => Answer} [change] */
function frozen(answers, change) {
  return async (/** @type {any} */ route) => {
    const req = route.request();
    const key = req.url();
    if (!answers.has(key)) {
      answers.set(key, route.fetch().then(async (/** @type {any} */ r) => {
        const headers = { ...r.headers() };
        delete headers["content-length"];     // (the body is given as it was read: decoded, its own length)
        delete headers["content-encoding"];
        delete headers["set-cookie"];
        return { status: r.status(), headers, body: await r.body() };
      }).catch(() => null));
    }
    const got = await answers.get(key);
    if (!got) { answers.delete(key); return route.abort(); }   // (nothing answered: asked again next time, not kept)
    return route.fulfill(change ? change(key, got) : got);
  };
}

/** @param {any} target */
function fontsFirst(target) {
  return target.addInitScript((/** @type {string} */ pageData) => {
    const real = globalThis.fetch;
    let ready = /** @type {Promise<unknown>|null} */ (null);
    const fonts = () => ready || (ready = new Promise((ok) => {
      if (globalThis.document.readyState === "complete") ok(undefined); else globalThis.addEventListener("load", ok, { once: true });
    }).then(() => Promise.all([...globalThis.document.fonts].map((f) => f.load().catch(() => null)))));
    globalThis.fetch = /** @this {unknown} */ function (input, init) {
      const u = new URL(typeof input === "string" ? input : input instanceof URL ? input.href : input.url, globalThis.location.href);
      return u.pathname.startsWith(pageData) ? fonts().then(() => real.call(this, input, init)) : real.call(this, input, init);
    };
  }, DATA);
}

/** @param {any} page */
async function settle(page) {
  await page.evaluate(async () => {
    await globalThis.document.fonts.ready;
    await new Promise((ok) => { globalThis.requestAnimationFrame(() => globalThis.requestAnimationFrame(ok)); });
  });
}

/** @param {any} ctx */
function watch(ctx) {
  return ctx.addInitScript(() => {
    /** @type {string[]} */
    const heard = [];
    /** @type {string[]} */
    const thrown = [];
    Object.defineProperty(globalThis, "__stillBlocked", { value: heard });
    Object.defineProperty(globalThis, "__stillThrown", { value: thrown });
    // (a script's own error, on the window: a file cut short, a name it calls that isn't there — not an image that
    // didn't load, which reaches the window only while being captured)
    globalThis.addEventListener("error", (e) => {
      if (!e.message) return;
      const line = e.message + (e.filename ? " (" + (String(e.filename).split("?")[0] || "").split("/").pop() + (e.lineno ? ":" + e.lineno : "") + ")" : "");
      if (!thrown.includes(line)) thrown.push(line);
    });
    globalThis.document.addEventListener("securitypolicyviolation", (e) => {
      const what = String(e.blockedURI || "").replace(/^https?:\/\/[^/]+/, "").split("?")[0] || "inline";
      const from = e.sourceFile ? ", from " + String(e.sourceFile).split("/").pop() + (e.lineNumber ? ":" + e.lineNumber : "") : "";
      const line = `${what} (${e.effectiveDirective || e.violatedDirective}${from})`;
      if (!heard.includes(line)) heard.push(line);
    });
  });
}

/** @param {any} page @param {string[]} [words] */
async function unfinished(page, words) {
  return page.evaluate((/** @type {string[]} */ sought) => {
    /** @type {string[]} */
    const blocked = /** @type {any} */ (globalThis).__stillBlocked || [];
    if (blocked.length) return "its security policy blocked " + blocked.slice(0, 3).join("; ") + (blocked.length > 3 ? ` (and ${blocked.length - 3} more)` : "");
    const want = new Set((sought || []).map((w) => String(w).replace(/\s+/g, " ").trim()).filter(Boolean));
    if (!want.size || !globalThis.document.body) return "";
    const longest = Math.max(...[...want].map((w) => w.length));
    for (const el of globalThis.document.body.querySelectorAll("*")) {
      const text = (el.textContent || "").replace(/\s+/g, " ").trim();
      if (text.length > longest || !want.has(text)) continue;
      const r = el.getBoundingClientRect(), cs = globalThis.getComputedStyle(el);
      if (r.width > 0 && r.height > 0 && cs.visibility !== "hidden") {
        /** @type {string[]} */
        const thrown = /** @type {any} */ (globalThis).__stillThrown || [];
        return `it still said "${text}" (the page hadn't finished drawing` + (thrown.length ? `: a script of it failed, ${thrown[0]}` : "") + ")";
      }
    }
    return "";
  }, words || []);
}

// sides: {name: {box: {x, y, w, h} (page coordinates) or null, anchor: the same or null, part?: the same (the part of the
// page the anchor is in: placed), size: {w, h} (the page's)}};
// opts: {minW, minH, maxH, pad}. Returns null when no side has the element, else {clips: {name: {x, y, width, height}},
// aligned, placed?: [the sides the element isn't on, cropped by their anchor]}: one size for every side (never narrower
// than minW, shorter than minH — a thin row comes with what's round it, not as a strip of the page — nor taller than
// maxH, nor bigger than the smallest page), the element at the same offset in each side's crop (centred across, pad
// below the crop's top) wherever the element is on that side's page. A side without the element is cropped round its
// anchor (placed); with no anchor, where the first side that has it has it (that spot of the page, for what was there).
// aligned is false when a page's edge kept a crop from being put round its element at that same offset: the pictures
// then don't show the element at the same spot, and the tool says so rather than comparing them as if they did.
/** @typedef {{ x: number, y: number, w: number, h: number }} Box */
/** @typedef {{ box: Box | null, anchor?: Box | null, part?: Box | null, size: { w: number, h: number }, placed?: boolean }} Side */
/** @param {Record<string, Side>} sides @param {{ minW?: number, minH?: number, maxH?: number, pad?: number }} [opts] */
function crops(sides, opts) {
  const { minW = 640, minH = 0, maxH = 440, pad = 24 } = opts || {};
  const all = Object.entries(placed(sides, maxH - 2 * pad));
  const found = /** @type {[string, Side & { box: Box }][]} */ (all.filter(([, s]) => s.box));
  const lead = found[0];
  if (!lead) return null;
  const bw = Math.max(...found.map(([, s]) => s.box.w)), bh = Math.max(...found.map(([, s]) => s.box.h));
  const pw = Math.min(...all.map(([, s]) => s.size.w)), ph = Math.min(...all.map(([, s]) => s.size.h));
  const width = Math.max(1, Math.min(pw, Math.max(minW, bw + 2 * pad)));
  const height = Math.max(1, Math.min(ph, Math.max(minH, bh + 2 * pad), maxH));
  const clamp = (/** @type {number} */ v, /** @type {number} */ lo, /** @type {number} */ hi) => Math.min(Math.max(v, lo), Math.max(lo, hi));
  // the element's offset in the crop, the one every side shares: as wanted, or as near as every page's edges allow
  /** @param {number} want @param {(b: Box) => number} at @param {(s: Side) => number} room */
  const offset = (want, at, room) => {
    const lo = Math.max(...found.map(([, s]) => at(s.box) - room(s))), hi = Math.min(...found.map(([, s]) => at(s.box)));
    return { o: clamp(want, lo, hi), fits: lo <= hi };
  };
  const ox = offset((width - bw) / 2, (b) => b.x, (s) => s.size.w - width);
  const oy = offset(pad, (b) => b.y, (s) => s.size.h - height);
  const first = lead[1].box;
  /** @type {Record<string, { x: number, y: number, width: number, height: number }>} */
  const clips = {};
  let aligned = ox.fits && oy.fits;
  for (const [name, s] of all) {
    const b = s.box || first;
    const x = clamp(b.x - ox.o, 0, s.size.w - width), y = clamp(b.y - oy.o, 0, s.size.h - height);
    if (s.box && (Math.abs(b.x - x - ox.o) > 0.5 || Math.abs(b.y - y - oy.o) > 0.5)) aligned = false;
    clips[name] = { x, y, width, height };
  }
  const stood = all.filter(([, s]) => s.placed).map(([name]) => name);
  return { clips, aligned, ...(stood.length ? { placed: stood } : {}) };
}
// A side the element isn't on (a new rule's markup, not in the Before) that has an anchor — the nearest thing round the
// element that both sides have (callboard/style-sample.js anchor: an id, or the same words) — cropped round that anchor,
// so its picture is of the same part of the page (the same setting, the same card), not of the same page coordinates,
// which a page laid out again above it puts somewhere else entirely. When the element and its anchor fit in one picture
// together (fit: their height, at most), each side is pictured whole round both: the side that has the element, its
// anchor and the element; the side that hasn't, its anchor and as much below and beside it — the card as it was, next to
// the card with the new part in it, lined up on the anchor. Too far apart for that (a new step at the foot of a long
// list), the side without it is pictured round the part of the page its anchor is in (part: the card, as style-sample.js
// frame finds it; else the anchor alone) — what that part was before the element came — never at the element's distance
// from the anchor, which on a page that changed below the anchor lands on something else. A side with no anchor keeps no
// box (cropped where the other side has it).
/** @param {Box} a @param {Box} b @returns {Box} */
const union = (a, b) => {
  const x = Math.min(a.x, b.x), y = Math.min(a.y, b.y);
  return { x, y, w: Math.max(a.x + a.w, b.x + b.w) - x, h: Math.max(a.y + a.h, b.y + b.h) - y };
};
/** @param {Record<string, Side>} sides @param {number} [fit] @returns {Record<string, Side>} */
function placed(sides, fit) {
  const from = /** @type {(Side & { box: Box, anchor: Box }) | undefined} */ (Object.values(sides).find((s) => s.box && s.anchor));
  if (!from) return sides;
  const both = union(from.box, from.anchor), whole = fit === undefined || both.h <= fit;
  return Object.fromEntries(Object.entries(sides).map(([name, s]) => {
    if (s.box) return [name, whole && s.anchor ? { ...s, box: union(s.box, s.anchor) } : s];
    if (!s.anchor) return [name, s];
    const box = whole ? { x: s.anchor.x + both.x - from.anchor.x, y: s.anchor.y + both.y - from.anchor.y, w: both.w, h: both.h } : s.part || s.anchor;
    return [name, { ...s, placed: true, box }];
  }));
}

module.exports = { SHOT, isData, ofData, dataAt, frozen, fontsFirst, settle, watch, unfinished, crops, placed };
