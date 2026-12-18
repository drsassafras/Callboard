// callboard's scripts as TypeScript's check reads them (jsconfig.json): the globals the pages are handed, and the types
// their JSDoc names. Nothing here ships: it's what the scripts already are, written down for the check.

// What the page is handed: the theme kit's scripts (theme.js, decor.js), the settings' drawer (settingslib/settings.js),
// the identicon (ui/identicon.js), devpage.py's beat (it calls the page's pageLost, pageStale and pageFresh), and
// Trusted Types where the browser has them (the scripts ask first)
declare function stIdenticon(id: string): string;
declare const SettingsLib: any;
interface Window {
  PCDECOR?: any; PCTHEME?: any; SettingsLib: any;
  pageLost?(): void; pageStale?(): void; pageFresh?(): void;
  trustedTypes?: { createPolicy(name: string, rules: { createHTML?(s: string): string; createScriptURL?(s: string): string }): { createHTML(s: string): any; createScriptURL(s: string): any } };
  // the page checks' own (templates/pagechecks/pagechecks.js), set in the page they draw and read back from it
  __cb: any; __cbDated: any; __cbDatedObserver: any; __cbUsed: any; __cbLoose: any; __cbBlocked: any; __cbTabbed: any; __cbTabId: any; __cbTabLook: any; __cbTabEl: any; __cbTabFirst: any;
}
// The settings' drawer keeps its own on the elements it draws: how a row hides, tidies and writes
interface Element { __setHide?: any; __setShow?: any; __setTidy?: any; __setWrite?: any; }
// A toast's timer, kept on its element
interface HTMLElement { _t?: any; }
// Chromium's own, where it has it (the page checks ask first)
interface Document { featurePolicy?: any; }

// The element an event came from or a lookup found, as the scripts read it: a form field, a <details>, a link, or anything
// with data-*. The pages are HTML (the SVG they draw isn't looked up), so a lookup's Element is one of these.
type Field = Listens & { closest(selectors: string): Field | null } & HTMLInputElement & HTMLDetailsElement & Pick<HTMLAnchorElement, "href">;
// A handler's event (/** @param {On<MouseEvent>} ev */): its target a Field
type On<E extends Event = Event> = E & { target: Field; currentTarget: Field; relatedTarget: Field | null };
// A handler reads its event as On<…>: the event's own type is still checked against the event's name. A Field's own
// (Listens) come first, as <details> and the rest name theirs; the page's own (addEventListener, as window's) likewise
interface Listens { addEventListener<K extends keyof HTMLElementEventMap>(type: K, listener: (this: Field, ev: On<HTMLElementEventMap[K]>) => any, options?: boolean | AddEventListenerOptions): void; }
declare function addEventListener<K extends keyof WindowEventMap>(type: K, listener: (this: Window, ev: On<WindowEventMap[K]>) => any, options?: boolean | AddEventListenerOptions): void;
interface HTMLElement { addEventListener<K extends keyof HTMLElementEventMap>(type: K, listener: (this: HTMLElement, ev: On<HTMLElementEventMap[K]>) => any, options?: boolean | AddEventListenerOptions): void; }
interface Document { addEventListener<K extends keyof DocumentEventMap>(type: K, listener: (this: Document, ev: On<DocumentEventMap[K]>) => any, options?: boolean | AddEventListenerOptions): void; }
interface Window { addEventListener<K extends keyof WindowEventMap>(type: K, listener: (this: Window, ev: On<WindowEventMap[K]>) => any, options?: boolean | AddEventListenerOptions): void; }
interface ParentNode { querySelector(selectors: string): Field | null; querySelectorAll(selectors: string): NodeListOf<Field>; readonly children: HTMLCollectionOf<Field>; }
interface Element { closest(selectors: string): Field | null; }
interface Document { getElementById(elementId: string): Field | null; }

// Playwright, which the scripts that draw pages load where it's installed (style-sample.js, the page checks): its types
// aren't fetched with TypeScript, so what it hands back is read as it comes
declare module "playwright";
// the page checks' own helpers in a page they draw (templates/pagechecks/pagechecks.js inPage), as webcheck.js reads them there
declare var __cb: any;
// axe-core, which webcheck.js puts in each page it checks for accessibility: its run, and what it hands back as webcheck.js reads it
declare var axe: { run(context: Document | { include: Element[] }, options: unknown): Promise<{ violations: { id: string, impact: string, help: string, nodes: { target: string[] }[] }[] }> };
// What the dev UI's API answers (/api/view, /api/config…), read field by field as each page needs it
type Row = Record<string, any>;
