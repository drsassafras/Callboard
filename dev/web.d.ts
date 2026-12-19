// callboard's scripts as TypeScript's check reads them (jsconfig.json): the globals the pages are handed, and the types
// their JSDoc names. Nothing here ships: it's what the scripts already are, written down for the check.

// What the page is handed: the theme kit's scripts (theme.js, decor.js), the settings' drawer (settingslib/settings.js),
// the identicon (ui/identicon.js), devpage.py's beat (it calls the page's pageLost, pageStale and pageFresh), and
// Trusted Types where the browser has them (the scripts ask first)
declare function stIdenticon(id: string): string;
// The settings' drawer (settingslib/settings.js: MyStandards' settingslib), as that script makes it
type SettingsLibrary = typeof import("../callboard/settingslib/settings.js");
declare const SettingsLib: SettingsLibrary;
// The theme kit's (ui/theme: theme.js and static/decor.js): a theme and mode as chosen ({"theme", "mode"}: this
// device's own, or the page's), and the decorations drawn for it
type ThemeChoice = Record<string, string>;
interface Theme { apply(): void; use(sel: { theme: string; mode: string }, info?: Record<string, { spots: number; vines: boolean; film: boolean; grapes: boolean }>): void; own(): ThemeChoice | null; setOwn(o: ThemeChoice | null): void; }
interface Decor { paint(given?: Element): void; themed(): void; tab(px: number): string; }
interface Window {
  PCDECOR?: Decor; PCTHEME?: Theme; SettingsLib: SettingsLibrary;
  pageLost?(): void; pageStale?(): void; pageFresh?(): void;
  trustedTypes?: { createPolicy(name: string, rules: { createHTML?(s: string): string; createScriptURL?(s: string): string }): { createHTML(s: string): string; createScriptURL(s: string): string } };
  // the page checks' own (templates/pagechecks/pagechecks.js), set in the page they draw and read back from it
  __cb: any; __cbDated: any; __cbDatedObserver: any; __cbUsed: any; __cbLoose: any; __cbBlocked: any; __cbTabbed: any; __cbTabId: any; __cbTabLook: any; __cbTabEl: any; __cbTabFirst: any;
}
// The settings' drawer keeps its own on the elements it draws: how a row hides, tidies and writes
interface Element { __setHide?(pinned: boolean): void; __setShow?(pinned: boolean): void; __setTidy?(): void; __setWrite?(value: unknown): void; }
// A toast's timer, kept on its element
interface HTMLElement { _t?: ReturnType<typeof setTimeout>; }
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
// aren't fetched with TypeScript, so what it hands back is read as it comes (the page checks' template) or as the
// scripts that type it use it (Pw below)
declare module "playwright";
// the page checks' own helpers in a page they draw (templates/pagechecks/pagechecks.js inPage), as webcheck.js reads them there:
// a control that opens something, found again by its print ({tag, w: its words, k: its key, n: which of those it is})
// still.js watch's, in a page it watches: what its security policy blocked, and the errors its scripts threw
declare var __stillBlocked: string[] | undefined;
declare var __stillThrown: string[] | undefined;
interface CbPrint { tag: string; w: string; k: string; n?: number }
declare var __cb: { list(kind: string): CbPrint[]; find(kind: string, print: CbPrint): HTMLElement | null; open(el: Element | null): boolean; shown(el: Element | null): boolean };
// axe-core, which webcheck.js puts in each page it checks for accessibility: its run, and what it hands back as webcheck.js reads it
declare var axe: { run(context: Document | { include: Element[] }, options: unknown): Promise<{ violations: { id: string, impact: string, help: string, nodes: { target: string[] }[] }[] }> };
// What the dev UI's API answers (/api/view, /api/config…), read field by field as each page needs it
type Row = Record<string, any>;

// ---------------------------------------------------------------- what the scripts Node runs load where it's installed
// The tools webcheck.js, browsers.js, still.js and style-sample.js load from a folder of the project's (or callboard's
// own, fetched at its pin), not from callboard: their types aren't fetched with TypeScript. Each is written down here as
// the scripts use it, no more, by the name it's loaded by (cli.js loaded: Packages[name]), so what it hands back is
// checked where it's read.

// Playwright, as the scripts that draw pages use it
declare namespace Pw {
  interface BrowserType { launch(options?: { executablePath?: string }): Promise<Browser>; }
  interface Browser {
    newContext(options?: Record<string, unknown>): Promise<Context>;
    newPage(options?: Record<string, unknown>): Promise<Page>;
    close(): Promise<void>;
    version(): string;
  }
  // (a context, or a page: a script run in each page before its own)
  interface Scripted {
    addInitScript<A>(script: (arg: A) => unknown, arg: A): Promise<void>;
    addInitScript(script: () => unknown): Promise<void>;
  }
  interface Context extends Scripted {
    newPage(): Promise<Page>;
    close(): Promise<void>;
    route(url: string, handler: (route: Route) => unknown): Promise<void>;
    newCDPSession(page: Page): Promise<CDPSession>;
    clock: { setFixedTime(time: number | string | Date): Promise<void> };
  }
  interface Page extends Scripted {
    evaluate<R>(script: () => R): Promise<Awaited<R>>;
    evaluate<R, A>(script: (arg: A) => R, arg: A): Promise<Awaited<R>>;
    goto(url: string): Promise<Response | null>;
    waitForTimeout(ms: number): Promise<void>;
    waitForSelector(selector: string, options?: { timeout?: number }): Promise<unknown>;
    setContent(html: string): Promise<void>;
    addScriptTag(options: { content: string }): Promise<unknown>;
    screenshot(options?: Record<string, unknown>): Promise<Buffer>;
    locator(selector: string): Locator;
    context(): Context;
    close(): Promise<void>;
    on(event: "dialog", handler: (dialog: { dismiss(): Promise<void> }) => unknown): void;
    on(event: "response", handler: (response: Response) => unknown): void;
    keyboard: { press(key: string): Promise<void> };
  }
  interface Locator {
    first(): Locator;
    click(options?: { timeout?: number }): Promise<void>;
    fill(value: string, options?: { timeout?: number }): Promise<void>;
  }
  interface Request { url(): string; method(): string; }
  // (an answer the page was given, or one fetched for it: route.fetch)
  interface Answer { status(): number; headers(): Record<string, string>; body(): Promise<Buffer>; }
  interface Response extends Answer { url(): string; request(): Request; }
  interface Route {
    request(): Request;
    fetch(options?: { url?: string }): Promise<Answer>;
    fulfill(options: { status?: number; headers?: Record<string, string>; contentType?: string; body?: string | Buffer; response?: Answer }): Promise<void>;
    continue(): Promise<void>;
    abort(): Promise<void>;
  }
  // (Chromium's devtools, as style-sample.js forces a state: what each of its commands answers)
  interface CDPSession {
    send(method: "DOM.getDocument", params: { depth: number }): Promise<{ root: { nodeId: number } }>;
    send(method: "DOM.querySelectorAll", params: { nodeId: number; selector: string }): Promise<{ nodeIds: number[] }>;
    send(method: string, params?: Record<string, unknown>): Promise<unknown>;
  }
}

// TypeScript's own API (the TypeScript pinned with typescript-eslint), as webcheck.js builds the program the typed rules read
interface TsHost { getSourceFile(file: string, how: unknown, ...rest: unknown[]): unknown; fileExists(file: string): boolean; readFile(file: string): string | undefined; }
interface TsApi {
  sys: { readFile(file: string): string | undefined };
  readConfigFile(file: string, read: (file: string) => string | undefined): { config?: unknown };
  parseJsonConfigFileContent(json: unknown, sys: TsApi["sys"], base: string): { options: Record<string, unknown>; fileNames: string[] };
  createCompilerHost(options: Record<string, unknown>, parents?: boolean): TsHost;
  createSourceFile(file: string, text: string, how: unknown, parents?: boolean): unknown;
  createProgram(options: { rootNames: string[]; options: Record<string, unknown>; host: TsHost }): unknown;
}

// MDN's compatibility data: a feature (its path, html.elements.input.type_date), what it says of each browser's support
interface BcdStatement { version_added?: string | boolean | null; version_removed?: string | boolean | null; flags?: unknown; prefix?: string; alternative_name?: string; partial_implementation?: boolean }
interface BcdCompat { support: Record<string, BcdStatement | BcdStatement[] | undefined> }
interface BcdNode { [key: string]: unknown; __compat?: BcdCompat }
interface Bcd extends BcdNode { browsers: Record<string, { name: string } | undefined>; html: { elements: Record<string, BcdNode | undefined> } }
// caniuse's, as installed beside Browserslist: each browser's versions, when each came out and its share of the people browsing
interface CaniuseAgent { release_date?: Record<string, number | null>; usage_global?: Record<string, number> }

// What a tool says it found in a file: Stylelint's, ESLint's, html-validate's
interface StylelintResult { source: string; warnings: { line: number; column: number; severity: string; text: string; rule: string }[]; invalidOptionWarnings?: { text: string }[] }
interface LintMessage { line: number; column: number; severity: number; message: string; ruleId: string | null; selector?: string | null }
interface LintResult { filePath: string; messages: LintMessage[] }
interface HtmlElementSeen { tagName?: string }
interface HvRule {
  report(node: unknown, message: string, location?: unknown): void;
  on(event: "tag:start", handler: (event: { target?: HtmlElementSeen }) => void): void;
  on(event: "attr", handler: (event: { target?: HtmlElementSeen; key?: string; value?: unknown; keyLocation?: unknown }) => void): void;
}
interface HtmlValidator { validateFile(file: string): Promise<{ results: LintResult[] }>; validateString(html: string, name: string): Promise<{ results: LintResult[] }>; }
interface Eslint { lintFiles(patterns: string[]): Promise<LintResult[]>; lintText(code: string, options: { filePath: string }): Promise<LintResult[]>;
  isPathIgnored(filePath: string): Promise<boolean>; calculateConfigForFile(filePath: string): Promise<{ rules?: Record<string, unknown> } | undefined>; }

// Each by the name it's loaded by
interface Packages {
  playwright: { chromium: Pw.BrowserType };
  stylelint: { lint(options: { files?: string[]; code?: string; codeFilename?: string; config: Record<string, unknown>; configBasedir?: string }): Promise<{ results: StylelintResult[] }> };
  postcss: (plugins: unknown[]) => { process(css: string, options: Record<string, unknown>): Promise<{ css: string; map: { toJSON(): unknown } }> };
  "postcss-preset-env": (options: Record<string, unknown>) => unknown;
  "source-map-js": { SourceMapConsumer: new (map: unknown) => { originalPositionFor(at: { line: number; column: number }): { line: number | null; column: number | null } } };
  eslint: { ESLint: new (options: Record<string, unknown>) => Eslint };
  "@eslint/js": { configs: { recommended: unknown } };
  "eslint-plugin-compat": { configs: Record<string, unknown> };
  globals: { browser: Record<string, boolean | string>; node: Record<string, boolean | string> };
  "@typescript-eslint/parser": unknown;
  typescript: TsApi;
  browserslist: ((queries: string | string[], options?: { path?: string }) => string[]) & { coverage(browsers: string[], region?: string): number };
  "html-validate": { Rule: new () => HvRule; HtmlValidate: new (config: Record<string, unknown>) => HtmlValidator };
  "@mdn/browser-compat-data": Bcd;
  "caniuse-lite": { agents: Record<string, CaniuseAgent | undefined> };
  "caniuse-lite/package.json": { version: string };
}
