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
// What webcheck.js keeps in a page it waits on to be still (quiet): when its document last changed, and whether that's watched
declare var __cbStill: { last: number, watched?: boolean } | undefined;
// axe-core, which webcheck.js puts in each page it checks for accessibility: its run, and what it hands back as webcheck.js reads it
declare var axe: { run(context: Document | { include: Element[] }, options: unknown): Promise<{ violations: { id: string, impact: string, help: string, nodes: { target: string[] }[] }[] }> };
// What the dev UI's API answers (/api/view, /api/config…), read field by field as each page needs it
/** What h puts on an element: each attribute, a handler (on…) or its words (says). */
type Attrs = Record<string, unknown>;
/** What a tab keeps of the page for a reload (sessionStorage "callboard.kept"). */
interface KeptState { open?: string; tset?: string; gopen?: Record<string, boolean>; boxes?: Record<string, boolean>; scroll?: Record<string, number> }

// ---------------------------------------------------------------- what the dev UI's server answers (callboard/devui.py)
// Each answer as callboard/devui.py makes it, field by field as the page reads it. An answer the page couldn't get is
// kept as an AskFailed in its place (ask).
interface AskFailed { error: string; gone: boolean; blocked: boolean }
/** A block's output (/api/output). */
interface LogRead { id: string; run: string; text: string; cut: boolean }
/** What a block's tool wrote of its run (callboard/progress.py's detail): a page by its kind. */
interface Detail { kind?: string; [field: string]: unknown }
/** A block's detail (/api/detail). */
interface DetailRead { id: string; run: string; detail: Detail | null }
/** What ask keeps, by block: null while it's asked, then the answer or why there's none. */
type Kept<T> = Record<string, T | AskFailed | null>;
/** The board as the page last drew it, kept in sessionStorage for the next load. */
interface Drawn { view?: View; where?: string; detail?: DetailRead | null }
/** The part of a check run its own page draws (KINDS.checks). */
interface CheckTools { tools: ToolRun[]; files?: string[] }

// /api/run: the board as it stands (devui.py view). A block: one check's card (callboard/board.py's section, as the
// newest record that has it says it, with what the page adds)
interface BlockBar { name: string; done: number; total: number; bad: number; warned: number; skipped: number; passed: number | null; label: string;
  unit: string; workers: number | null; peak: number | null; tests: number | null; ticking: boolean; share: number | null }
interface Issue { level: string; text: string; fix?: string; where?: string; more?: string[] }
interface BlockBefore { state: string; status: string; last: string; ended: number | null; run: string }
interface Block {
  id: string; title: string; page: string; key: string; state: string; shown: string; status: string; note: string; last: string;
  rc: number | null; log?: string; started: number | null; ended: number | null; cpu?: number | null; bar: BlockBar | null; issues: Issue[];
  warned?: number; lights?: Record<string, string>; lights_why?: Record<string, string>; aside?: string; run: string;
  before: BlockBefore | null; live: boolean; detail: boolean; cmd: string; fresh?: boolean;
  opens?: { label: string; what: string; open: boolean; said: string; waits: boolean | null; count: number | null };
  acts?: { label: string; what: string; running: boolean; queued: boolean; said: string; waits: boolean; count: number | null };
}
interface RunJob { what: string; running: boolean; rc: number | null }
interface RunLine { run: string; kind: string; mode: string; only: string; header: string[]; commit: string; started: number | null; ended: number | null;
  done: boolean; live: boolean; aborted: boolean; blocks: Record<string, string> }
interface View {
  header: string[]; commit: string; mode: string; run: string;
  context: { rules: string; phase: string; tag: string; gate: string; diff: boolean | string; branch: string };
  focus: string; why: string; gates: Record<string, string> | null; lights: Record<string, string>; hub_key: string; letters: Record<string, string>;
  started: number | null; ended: number | null; live: { run: string; kind: string; header: string[] } | null;
  blocks: Block[]; modules: string[] | null; jobs: Record<string, RunJob>; queued: string[]; wanted: string; history: RunLine[]; project: string;
}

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
    on(event: "request" | "requestfinished" | "requestfailed", handler: (request: Request) => unknown): void;
    keyboard: { press(key: string): Promise<void> };
  }
  interface Locator {
    first(): Locator;
    click(options?: { timeout?: number }): Promise<void>;
    fill(value: string, options?: { timeout?: number }): Promise<void>;
  }
  interface Request { url(): string; method(): string; resourceType(): string; }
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

// /api/hello, and Status.hello: who answers on the remote (devui.py who), or why nothing does
interface Who { url: string; error?: string; fingerprint?: string; name?: string; version?: string; product?: string;
  identity?: { id: string; short: string; source: string; name: string } }
// /api/status: how the remote stands beside the code picked (callboard status <code> --json, with who answers there), or
// why it couldn't be asked. The page marks one it's asking again (again) or that a run from here made out of date (stale).
interface Status {
  error?: string; slow?: boolean; mode?: string; app?: string; label?: string; host?: string; web_port?: number | null; os?: string; formula?: string;
  reachable?: boolean; dest?: string; commit?: string; remote?: string; owed?: string; restarted_at?: number | null;
  changes?: { known?: boolean; total?: number; changed?: number; new?: number; deleted?: number };
  pushed?: { at?: number; mode?: string; commit?: string } | null;
  hello?: Who; mark?: string; shows?: string; stale?: boolean; again?: boolean;
}
// /api/projects: the projects callboard has run in, each a page of its own (/api/open-project opens one)
interface ProjectListed { name: string; path: string; icon?: string; current: boolean; open?: boolean }
// what a button's POST answers: done, and what it wrote or did
interface Done { ok?: boolean; queued?: boolean; said?: string; path?: string; text?: string; name?: string; version?: string; what?: string; already?: boolean; current?: boolean;
  changed?: string[]; fetched?: string[]; failed?: string[]; templates?: string[] }

// /api/gates: the Gates page (devui.py gates). What belongs to each gate (StageSpec: its branches, kinds of tag, the
// events GitHub runs there), the starting points (layouts), each integration's rules at each gate, the release's notes
interface StageSpec { branches?: string[]; tags?: string[]; warn_tags?: string[]; github?: string[] }
interface RuleRow { level: string; text: string }
interface StageParts { stage: Record<string, StageSpec>; layouts: Record<string, { title: string; gate: Record<string, StageSpec> }>; layout: string;
  events: string[]; tag_kinds: string[]; tag_patterns: Record<string, string>; used: string[] }
interface GateListed { id: string; diff: boolean; base: string }
interface ChangeNote { path: string; type?: string; summary?: string; breaking?: boolean; typed?: boolean; problems?: string[] }
interface Gates extends StageParts {
  github: { enabled: boolean } & Record<string, boolean>; workflow: boolean; workflow_path: string; hook: string; local_only: boolean; defaults: boolean;
  local_name: string; read_only: boolean; gates: GateListed[];
  grid: { id: string; title: string; kind: string; branches: string[]; gates: Record<string, RuleRow[] | null> }[];
  tags: Record<string, string>; branches: { release: string; development: string; default: string };
  version: string; last_release: string; notes_dir: string; notes: string[]; versioned: boolean; note_list: ChangeNote[]; message: string; areas: string[];
  version_files: string[]; manual: { item: string; done: boolean }[];
}
// /api/versioning: the Version card's choices (callboard/release.py bump_options, tag_options, next_up)
interface BumpOption { step: string; to: string; ok: boolean; why: string; default: boolean; reason: string }
interface TagOption { step: string; phase: string; words: string; tag: string; commits: string; why: string }
interface Versioning { bump: BumpOption[]; tagging: TagOption[]; next: string }
// /api/pins: each check tool's pin beside its newest release (callboard/pins.py cached); the page keeps {} while it's asked
interface Pin { id: string; name: string; version: string; newest: string; step: string; error: string }
interface Pins { pins?: Pin[]; error?: string }

// ---------------------------------------------------------------- /api/config: callboard.toml as the page reads it (devui.py's _config)
// A TOML file's tables as read: what the Config tabs edit and save. Free-form (each integration's own settings), so a
// value is narrowed where it's used (devui.html's tbl, list, text).
type TomlValue = string | number | boolean | TomlValue[] | TomlTable;
interface TomlTable { [key: string]: TomlValue | undefined }
// (what a field puts in a draft table: a value, or "", null or nothing to take the key out)
type PutValue = TomlValue | null | undefined;
// (what a field puts in a draft table: a value, or "", null or nothing to take the key out)
type PutValue = TomlValue | null | undefined;
// A setting as a kind's schema has it (policy.py's setting_view: Setting's fields, default and away)
interface SettingView {
  kind: string; doc: string; full_only: boolean; unit: string; tool: string; on: boolean; lang: string; label: string; grade: string; of: string; found: string;
  choices: [string, string, string, string][]; typed: string; says: string; unset: string; part: string; detect: string; reads: string; needs: string[]; through: string[];
  default: boolean | null; away: string;
}
interface Schema { title: string; doc: string; settings: Record<string, SettingView>; all?: Record<string, SettingView> }   // (all: the kind's every setting, where settings is a part of them)
// An integration as policy.py's integrations lists it (every one, the board's order)
interface Integration {
  id: string; title: string; kind: string; cmd: string; after: string[]; follows: string[]; stop_with: string[]; needs: string[]; enabled: boolean; ready: boolean;
  letter: string; doc: string; local: boolean; standard: boolean; requires: string[]; branches: string[]; gates: string[]; dev: boolean; priority: number; min_workers: number; missing: string[];
}
// An integration as a page draws it: the file's (Integration), or a catalogue entry's not in the file yet (its id and command alone)
type IntegrationLike = Partial<Integration> & { id: string; cmd: string };
// A tool's own setting, as the Integrations page draws it (toolsettings.py's OPTIONS, with what holds where)
// (a tool setting's value: a switch's, a number, a choice's word, a list's items; null where it's unset)
type OptionValue = string | number | boolean | string[] | null;
// What an option is with every layer that sets it (toolsettings.py's together)
interface ToolEffect { value?: OptionValue; from?: string; said?: Record<string, OptionValue>; overruled?: string[]; sources?: Record<string, string>; removed?: Record<string, string>; custom?: unknown }
interface ToolSetting {
  name: string; key: string; label: string; sub: string; kind: string; rule: string; info: string; flag?: string; flag_off?: string; default?: OptionValue; choices?: [OptionValue, string][];
  undo?: string[]; sep?: string; unit?: string; stricter?: string; stops?: number[]; pick?: boolean; part?: string; opt?: string; note?: string; positional?: boolean; open?: boolean;
  held: boolean; unset: OptionValue; caption: string; project?: OptionValue; effect?: ToolEffect | null; under: Record<string, ToolEffect | undefined>; undone: string[];
}
// A check tool's pin (catalog.py's tool_pins), and as a catalogue entry runs it (_entry)
interface ToolPin {
  id: string; name: string; version: string; get: string; package: string; config: string; upstream: string; major: number; how: string; beside?: string[]; fetched: boolean; requires?: string;
}
interface TemplateState { name: string; title: string; about: string; folder: string; settings: string; from: string; has_settings: boolean; checks: { id: string; about: string; opt_out: string | null }[];
  opt_out: string | null; unexplained: unknown; state: string; lines: string[] }
interface EntryTool extends ToolPin {
  option: string; default: boolean; doc: string; missing: string; template: TemplateState | null; used: boolean; on: boolean; applies: boolean; why_not: string; own: boolean; runs: boolean;
  measured?: { errors: number | null; findings: number | null; version: string | null; at: number | null; options: Record<string, unknown> };
  settings?: ToolSetting[]; settings_file?: string; settings_held?: boolean; settings_of?: string;
}
// What callboard init finds of a catalogue entry here (catalog.py's evidence)
interface Evidence { what: string; from: string; option?: string; needs?: string; missing: string; off: boolean; broken?: string }
// One entry of the Integrations page (catalog.py's _entry, tour_entry, tuck)
interface CatalogEntry {
  key: string; id: string; catalog: string; group: string; title: string; kind: string; cmd: string; about: string; why: string; langs: string[];
  in_file: boolean; enabled: boolean; ready: boolean; letter: string; after: string[]; local: boolean; standard: boolean; found: boolean; evidence: Evidence[];
  to_fetch_ids: string[]; missing: string[]; needs: string; tools: EntryTool[]; to_fetch: string[]; slow: boolean; network: boolean; can: boolean; why_not: string;
  applies: string; fits: { what: string; from: string }[]; looked_for: string; tucked: string; tucked_why: string;
  tour?: TourEntry; websecurity?: WsPage;
}
// The Tour (tour.py's facts): each formula here and its settings, what the files say, and what a push would run
interface TourSetting { name: string; type: string; list: boolean; computer: boolean; default: TomlValue | null; from: string; id: string }
interface TourFormula { id: string; title: string; error?: string; about?: string; status?: string; tested_on?: string[]; fits?: unknown; settings: TourSetting[] }
interface TourPush { formula: string; title: string; name: string; dest: string; paths: string[]; exclude: string[]; host: string; hosts: string[]; user: string; port: number; remote: string;
  steps: { step: string; says: string; run: string; wait: number | null }[] }
interface TourRemoteSaid { name: string; default: boolean; on: boolean; off: boolean; push: TourPush | null; error: string }
interface TourEntry { formulas: TourFormula[]; default: string; shared: TomlTable | null; local: TomlTable | null; set_up: boolean; off: boolean; push: TourPush | null; error: string;
  remotes: TourRemoteSaid[]; default_remote: string; page?: SettingsPage | null }
// The settings drawer's page (settingslib.py's page): each setting's definition and state, by id (as the Tour's are drawn)
interface PageSetting { id: string; label: string; kind: string; type?: string; saved: { key: string }; [more: string]: unknown }
interface SettingsPage { format: number; groups: Record<string, unknown>; sets: Record<string, unknown>; settings: Record<string, PageSetting>; states: Record<string, { default?: unknown; choices?: unknown; [more: string]: unknown }> }
// A remote looked at (/api/look: discover.py's lights): each step's light, and what to do next where one isn't green
interface LookNext { title: string; steps: string[]; copy: { text: string; says: string } | null; make_key: boolean; focus: string }
interface Light { step: string; status: string; text: string; detail: string; offers: { setting: string; value: TomlValue; says: string }[]; next: LookNext | null }
interface Look { asking?: boolean; lights: Light[] | null; at?: number; error?: string }
// Web Security's panel (websecurity.py's page)
/** A finding as a check's page has it (callboard/checks.py's Finding, with where: its path from the project's root). */
interface FindingRow {
  tool: string; path: string; line: number; col: number; severity: string; message: string; code: string; fixable: boolean; level: string; rule?: string; where?: string;
}
/** One tool of a check run (checks.py's _tool_detail). */
interface ToolRun {
  name: string; tool: string; version: string; ran: boolean; why: string; fix: string; facts: string[]; failed: boolean; level: string;
  findings: FindingRow[]; counts?: { errors: number; findings: number }; measured?: unknown;
}
/** A check run's page (checks.py's run: its detail). */
interface CheckRun {
  kind: string; result: string; files: string[]; level: string; rc: number; note: string; gates?: Record<string, string>;
  context: Record<string, unknown>; rules: string[]; skipped: string[]; tools: ToolRun[];
}
/** A dependency's row on the Dependencies page (callboard/upkeep.py's page). */
interface UpkeepDep { name: string; have: string; newest: string; state: string; level: string; where: string; package: string; kind: string }
interface UpkeepNews { name: string; have: string; newest: string; level: string; todo: string; auto: boolean }
interface UpkeepHeld { name: string; have: string; newest: string; hold: string }
/** The CVE look, as judged (callboard/cves.py's Judged). */
interface CvesJudged {
  act: [string, string][]; shown: number; handled: Record<string, string[]>; quiet: number; debian: number; decided: number; notes: string[];
  waiting: [string, string][]; waited: number;
}
/** The Dependencies page (upkeep.py's page). */
interface UpkeepPage {
  kind: "upkeep"; state: string; head: string; lines: string[]; where: string; step: string; stale: boolean; moves_on: unknown; error: string;
  deps: UpkeepDep[]; bumped: string[]; moved: string[]; prompts: string[]; news: UpkeepNews[]; held: UpkeepHeld[]; cves: CvesJudged | null;
  future: string | null; issues: { level: string; text: string; fix: string }[];
}
/** The copy's page (bin/callboard's sync). */
interface SyncPage {
  kind: "sync"; result: string; host: string; user: string; app: string; mode: string; dry_run: boolean; restart: boolean; restarted: boolean;
  source: string; dest: string; paths: string[]; files: string[]; changed: number;
}
interface I18nLanguage { code: string; name: string; done: number; total: number; pct: number; needs: number[]; problems: string[] }
interface I18nVariant { code: string; name: string; spellings: number; problems: string[] }
/** The Translations page (callboard/i18n.py's page, with the run's targets; its checks' detail beside it). */
interface I18nPage {
  kind: "i18n"; strict: boolean; texts: [string, string][]; languages: I18nLanguage[]; pct: number; variants: I18nVariant[]; preview: string[];
  problems: string[]; leftovers: string[]; targets?: Record<string, number>;
}
/** The release page (callboard/release.py). */
interface ReleasePage {
  kind: "release"; strict: boolean; ready: number; total: number; skipped: string[];
  checks: { name: string; ok: boolean; line: string; todo: string[]; level: string }[];
}
/** A run of the tests (callboard/unittests.py's detail). */
interface TestsPage {
  kind: "tests"; passed: number; failed: number; warnings: number; skipped: number; total: number; not_run: number; missing: number; took: number;
  workers: number; stopped: boolean; ran_on: string[]; failures: { kind: string; test: string; text: string; rerun?: string }[]; skips: unknown;
  times: [string, number][]; reused?: unknown;
}
/** The future run's page (callboard/previewsimage.py). */
interface FuturePage {
  kind: "future"; python: string; picks: { name: string; version: string; channel: string; why: string }[]; build: { ok: boolean | null; steps: number };
  parts: Record<string, TestsPage | null>; results: Record<string, { rc: number | null; last: string }>; note: string;
}
interface CoverageFile {
  path: string; lines: number; ran: number; pct: number; fresh: number; fresh_ran: number; missing: string;
  units: { kind: string; name: string; line: number; fresh: boolean; ran: boolean }[];
}
/** The Coverage page beyond its checks (callboard/coverage.py's page): its files take the place of the run's. */
interface CoveragePage {
  kind: "coverage"; note: string; tests: string; rules: Record<string, number | null>;
  totals: { lines: number; ran: number; pct: number; settled: number; settled_ran: number; settled_pct: number; fresh: number; fresh_units: number; fresh_reached: number };
  files: CoverageFile[];
}
interface Requirement {
  type: string; id: string; title: string; about: string; asks: string[]; state: string; where?: string; folder?: string; opt_out?: string; from?: string;
}
/** My standard's page (callboard/standard.py), and Shared Code's (callboard/shared.py, kind "shared"). */
interface StandardPage {
  kind: string; requirements: Requirement[]; path?: string; owners?: string[]; why?: string; root?: string;
  laid?: { id: string; title: string; asks: string[] }[];
}
interface HaTier { id: string; name: string; own: number; met: number; short: number; state: string; needs: string[]; asked: boolean }
interface HaRule { id: string; tier: string; asks: string; status: string; state: string; note: string; bad: boolean; how: string }
/** HA Quality Scale's page (callboard/haquality.py's page): its rules take the place of the run's. */
interface HaPage { kind: string; tier: string; reached: string; file: string; tiers: HaTier[]; rules: HaRule[] }
/** One web security check as the project stands (callboard/websecurity.py's rows, less its lines). */
interface WsCheck {
  id: string; template: string; of: string; about: string; reason: string | null; state: string; pages: number; held: number;
  setting: string; group: number; needs: string[]; plain: string; looks_for: string; why: string; unless: string;
  guards: string[]; cwe: number[]; browser: string[] | null; asvs: string[]; found: string[];
}
interface WsGroup { title: string; line: string; checks: string[] }
/** One of Web Security's settings (websecurity.py's settings). */
interface WsSetting { id: string; title: string; of: string; about: string; why: string; gate: string; state: string; checks: number; on: number; reason: string; groups: WsGroup[] }
interface WsSection { id: string; title: string; line: string; settings: string[] }
interface WsLayer { title: string; checks: string[]; browser: boolean }
/** An attack the checks stop (websecurity.py's THREATS and LAYERS). */
interface WsThreat { id: string; chip: string; title: string; plain: string; cwe: number[]; shuts: boolean; asvs: string[]; layers: WsLayer[] }
/** How far a feature reaches (browsers.py's support): per region, the share of people. */
interface Reach {
  coverage: Record<string, number>; without: Record<string, number>; missed: Record<string, number>; lacking: string[]; unknown: string[];
  targets: number; since: Record<string, string>; error?: string;
}
interface Support { ready: boolean; why?: string; targets: string[]; regions: { id: string; name: string }[]; data: Record<string, unknown>; features: Record<string, Reach> }
interface WsLetIn { kind: string; what: string; why: string; used: string; by: string[]; all: boolean }
interface WsAsked { ask: string; status: number | string }
interface WsCookie { name: string; http_only?: boolean; same_site?: string; set_by?: string[] }
interface WsPageRun {
  label: string; path: string; conforms: boolean; findings: string[]; used: string[]; blocked: string[]; cookies: WsCookie[];
  foreign: WsAsked[]; neighbour: WsAsked[]; wrong_host: WsAsked[]; injected: number | null; responses: number;
}
interface WsPageGroup { title: string; server: string; policies: string[]; lets_in: string[]; pages: WsPageRun[]; conforming: number }
interface WsWrites { writers: { file: string; changes: string }[]; exceptions: { path: string; line: number; kind: string; why: string }[] }
/** A Trusted Types policy the code makes (websecurity.py's policies). */
interface WsPolicy { name: string; path: string; line: number; makes: { kind: string; any: boolean }[]; why: string; takes: string }
/** What a route takes: "any" bytes, or each field and its kind. */
type WsTakes = "any" | Record<string, string> | null;
interface WsRoute { route: string; query: WsTakes; body: WsTakes; changes: string; serves: string }
interface WsAskedFor {
  level: string; why: string; tables: { file: string; routes: WsRoute[] }[]; found: { server: string; path: string; status: number | null }[];
  door: { tried: number; refused: number };
}
/** The Web Security block's page (callboard/websecurity.py's page). */
interface WsPage {
  kind: string; root: string; at: number | null; pages: number; conforming: number; security: WsCheck[]; settings: WsSetting[];
  sections: WsSection[]; threats: WsThreat[]; reach: Support;
  asvs: { version: string; read: string; requirements: Record<string, { level: number; text: string }> };
  cwe: Record<string, string>; let_in: WsLetIn[]; writes: WsWrites; policies: WsPolicy[]; asked: WsAskedFor; routes: unknown[]; groups: WsPageGroup[];
}
// What a detector found for a setting (detect.py's Finds)
interface Found { value: string; why: string; strong: boolean; use: string }
interface Finds { found: Found[]; known: string[] | null; unset: string[]; match: string; says: string }
// What the project's own tools hold already (baseline.py's rows)
interface BaselineRow { name: string; level: string; n?: number; tool?: string; unset?: boolean; source: string }
// A rule as the page's rows have it: a gate's table read (devui.html's ruleRows), or a floor under it (floorsOf)
interface PageRule { name: string; s: SettingView; level: string; n?: number; t?: TomlTable; nogit?: boolean; from?: string; source?: string; unset?: boolean; floor?: PageRule; ghost?: boolean; synth?: boolean; was?: string }
// A rule's row open to change (devui.html's DRAFT._edit): where (the rule list's key), which row, and what's typed so far
interface RuleEdit { at: string; id?: string; row?: PageRule; w: { nogit: boolean; level: string; n?: number; t?: TomlTable; auto?: boolean }; commit?: (paint?: boolean) => boolean }
// How a gate's rule list is drawn (devui.html's ruleList): what it's laid over, where it's from, and what's told of a change
interface RuleListOpts { move?: string; floor?: PageRule[] | null; from?: string; src?: Map<string, PageRule>; attach?: () => void; casc?: boolean; mode?: string; layered?: boolean;
  setMove?: (part: string, on: boolean) => void }
// What the Config tabs changed and haven't saved: each integration's table (by its id, as callboard.toml has it), and
// the page's own state beside it (each _name)
interface Draft {
  _pick?: string; _region?: string; _bmore?: Record<string, boolean>; _bcustom?: string; _fold?: Record<string, string>; _spec?: Record<string, TomlTable>;
  _multi?: Record<string, boolean>; _new?: { id: string; kind: string; title: string; cmd: string; idTyped?: boolean }; _edit?: RuleEdit; _gopen?: Record<string, boolean>; _gadd?: string;
  _typed?: Record<string, boolean>; _adding?: Record<string, string>; _more?: Record<string, boolean>; _scope?: Record<string, string>; tour?: TourDraft;
  [id: string]: unknown;
}
interface TourRemote { name: string; was: string; formula: string; on: boolean; values: TomlTable }
interface TourDraft { formula: string; values: TomlTable; def?: string; remotes?: TourRemote[] }
// My standard (devui.py's _standard)
interface StandardView {
  path: string; exists: boolean; error?: string; data: TomlTable; mine: boolean; why: string; marked?: boolean | null; unset?: boolean; owners?: string[]; short?: string[]; missing?: string[];
}
interface Config extends StageParts {
  path: string; read_only: boolean; data: TomlTable; local: TomlTable | null; local_path: string; local_only: boolean; defaults: boolean; has_project: boolean;
  local_name: string; baseline: Record<string, BaselineRow[]>; hook: string; notes: string[]; standard: StandardView; integrations: Integration[];
  gates: GateListed[]; rule_kinds: string[]; hub_key: string; said: Record<string, Record<string, string[]>>; kinds: string[]; tools: ToolPin[];
  catalog: CatalogEntry[]; languages: { code: string; name: string }[]; found: Record<string, Record<string, Finds>>; schemas: Record<string, Schema>;
}

// ---------------------------------------------------------------- /api/browsers: an integration's target browsers (browsers.py's report)
// What callboard/browsers.js worked out for one set of queries: the versions it names, and the share of people they cover by region
interface BrowserSet { browsers?: string[]; coverage?: Record<string, number>; error?: string }
interface BrowserShape { preset: string; leave: string[]; also: string[]; years?: number; limited?: boolean }
interface BrowserLayer extends BrowserSet { layer: string; queries: string[]; off?: boolean; said: BrowserShape; leave: Record<string, Record<string, number>> }
interface BrowserMiss { feature: string; partly: boolean; count: number; files: string[];
  browsers: { name: string; said: string; versions: string; id: string; query: string; kept_by?: string[]; cost?: Record<string, number> }[] }
interface Browsers {
  ready: boolean; why: string; regions: { id: string; name: string }[]; layers: BrowserLayer[]; none: boolean; effect: BrowserSet; saved: BrowserSet; unchecked: boolean;
  measured: (BrowserSet & { years?: number; limited?: boolean; queries?: string[]; held_by?: string; every?: boolean }) | null;
  years: { n: number; queries: string[]; with: string[]; coverage: Record<string, number>; coverage_with: Record<string, number> }[];
  limited: string[]; presets: { id: string; name: string; queries: string[]; coverage: Record<string, number> }[]; leave: { id: string; name: string; query: string }[];
  from: string; data: { own: boolean; version?: string; date?: number }; misses: BrowserMiss[];
}
