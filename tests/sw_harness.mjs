// Runs a generated service worker in a mock ServiceWorkerGlobalScope and checks one scenario.
// Usage: node tests/sw_harness.mjs <worker.js> <kill-switch.js> <scenario>. Prints "ok" and
// exits 0, or prints what went wrong and exits 1. tests/test_headers.py drives it.
import { readFileSync } from "node:fs";

const [workerPath, killSwitchPath, scenario] = process.argv.slice(2);
const WORKER = readFileSync(workerPath, "utf8");
const KILL_SWITCH = readFileSync(killSwitchPath, "utf8");
const ORIGIN = "https://ex.test";
const SCOPE = `${ORIGIN}/site/`;
const WASM = "pyodide/314.0.8/pyodide.asm.wasm";

// `store` is the browser's Cache Storage, shared by every site on the origin: pass the same one
// to model a returning visitor, or two sites on one host (`scope`).
function boot(source = WORKER, store = new Map(), scope = SCOPE) {
  const listeners = {};
  const fetched = [];
  const pending = [];
  const state = { failNetwork: false, unregistered: false, navigated: [] };
  const strip = (u) => { const x = new URL(u); x.search = ""; return x.href; };
  const cacheFor = (name) => {
    const m = store.get(name) ?? new Map();
    store.set(name, m);
    return {
      async match(req, opts) {
        const url = typeof req === "string" ? req : req.url;
        if (m.has(url)) return m.get(url);
        if (!opts?.ignoreSearch) return undefined;
        for (const [k, v] of m) if (strip(k) === strip(url)) return v;
        return undefined;
      },
      async put(req, res) { m.set(typeof req === "string" ? req : req.url, res); },
    };
  };
  const caches = {
    async open(name) { return cacheFor(name); },
    async keys() { return [...store.keys()]; },
    async delete(name) { return store.delete(name); },
  };
  const fetchMock = async (input) => {
    const url = typeof input === "string" ? input : input.url;
    fetched.push({ url, cache: typeof input === "string" ? "default" : input.cache });
    if (state.failNetwork) throw new TypeError("network down");
    return new Response(`body:${url}`, { status: 200 });
  };
  const self = {
    addEventListener(type, fn) { (listeners[type] ??= []).push(fn); },
    location: { origin: ORIGIN },
    registration: { scope, unregister: async () => { state.unregistered = true; return true; } },
    clients: {
      claim: async () => {},
      matchAll: async () => [{ url: `${scope}index.html`, navigate: async (u) => state.navigated.push(u) }],
    },
    skipWaiting: async () => {},
  };
  new Function("self", "caches", "fetch", source)(self, caches, fetchMock);
  const dispatch = async (type, event) => {
    for (const fn of listeners[type] ?? []) fn({ waitUntil: (p) => pending.push(p), ...event });
    await Promise.all(pending.splice(0));
  };
  const get = async (url, init = {}) => {
    const { mode, ...rest } = init;
    const request = new Request(url, rest);
    if (mode) Object.defineProperty(request, "mode", { value: mode });
    let responded;
    await dispatch("fetch", { request, respondWith: (p) => { responded = p; } });
    const res = responded ? await responded : undefined;
    await Promise.all(pending.splice(0));
    return res;
  };
  return { fetched, store, state, dispatch, get, urls: () => fetched.map((f) => f.url) };
}

function expect(ok, message) { if (!ok) throw new Error(message); }
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
// The same worker after a redeploy that changed the runtime or the wheels.
const rebuilt = (source) => source.replace(/PREFIX \+ "[0-9a-f]{16}"/, 'PREFIX + "ffffffffffffffff"');

const scenarios = {
  // An offline site must still make zero requests to other origins with the worker installed.
  async egress() {
    const sw = boot();
    await sw.dispatch("install", {});
    await sw.dispatch("activate", {});
    expect(await sw.get("https://cdn.jsdelivr.net/pyodide/v314.0.8/full/pyodide.mjs") === undefined, "cross-origin intercepted");
    expect(await sw.get("https://evil.test/site/pyodide/314.0.8/x.whl") === undefined, "other origin, same path intercepted");
    expect(await sw.get(`${ORIGIN}/other/index.html`) === undefined, "out-of-scope path intercepted");
    expect(sw.fetched.length === 0, `fetched ${JSON.stringify(sw.urls())}`);
  },
  async immutable() {
    const sw = boot();
    for (const rel of ["pyodide/314.0.8/pyodide.asm.wasm", "pyodide/314.0.8/numpy-2.4.6-cp314-cp314-pyemscripten_2026_0_wasm32.whl", "wheels/ab12cd34/greeter-0.1.0-py3-none-any.whl", "exlibris-py.0123abcd.js", "plotly.89abcdef.min.js"]) {
      await sw.get(SCOPE + rel);
      await sw.get(SCOPE + rel);
    }
    expect(sw.fetched.length === 5, `expected 5 network fetches, got ${JSON.stringify(sw.urls())}`);
    expect(sw.fetched.every((f) => f.cache === "no-cache"), "a cache miss did not revalidate");
  },
  // M36: the site's own lock and everything else a build rewrites come from the network.
  async perBuild() {
    const sw = boot();
    const rels = ["", "index.html", "pyodide/314.0.8/pyodide-lock.json", "vfs-files/app.py", "LICENSES/PACKAGES.md", "exlibris-py.js", "simple/tabulate/index.html"];
    for (const rel of rels) { await sw.get(SCOPE + rel); await sw.get(SCOPE + rel); }
    expect(sw.fetched.length === rels.length * 2, `expected every request on the network, got ${JSON.stringify(sw.urls())}`);
  },
  async offlineFallback() {
    const sw = boot();
    await sw.get(`${SCOPE}index.html`);
    sw.state.failNetwork = true;
    const res = await sw.get(`${SCOPE}?packages=six#code=abc`, { mode: "navigate" });
    expect(res && (await res.text()) === `body:${SCOPE}index.html`, "no cached shell for an offline navigation");
    let threw = false;
    try { await sw.get(`${SCOPE}vfs-files/never-seen.py`); } catch { threw = true; }
    expect(threw, "an uncached request did not fail while offline");
  },
  async ignored() {
    const sw = boot();
    expect(await sw.get(`${SCOPE}index.html`, { method: "POST" }) === undefined, "POST intercepted");
    expect(await sw.get(`${SCOPE}pyodide/314.0.8/pyodide.asm.wasm`, { headers: { range: "bytes=0-1" } }) === undefined, "range request intercepted");
    expect(await sw.get(`${SCOPE}sw.js`) === undefined, "the worker script itself intercepted");
    expect(sw.fetched.length === 0, "fetched something");
  },
  async rotation() {
    const visitor = new Map();
    const url = SCOPE + WASM;
    const first = boot(WORKER, visitor);
    await first.get(url);
    const again = boot(WORKER, visitor);
    await again.get(url);
    expect(again.fetched.length === 0, "an unchanged build refetched");
    const rotated = boot(rebuilt(WORKER), visitor);
    visitor.set("someone-elses-cache", new Map());
    await rotated.get(url);
    expect(rotated.fetched.length === 1, "a rotated build served the old cache");
    await rotated.dispatch("activate", {});
    const left = [...visitor.keys()].sort();
    expect(left.length === 2 && /^pyodidarian-sw-[0-9a-f]{8}-f{16}$/.test(left[0]) && left[1] === "someone-elses-cache", `caches left: ${left}`);
  },
  async killSwitch() {
    const visitor = new Map([["someone-elses-cache", new Map()]]);
    await boot(WORKER, visitor).get(SCOPE + WASM); // the retired worker's cache
    expect(visitor.size === 2, `the worker cached nothing: ${[...visitor.keys()]}`);
    const sw = boot(KILL_SWITCH, visitor);
    await sw.dispatch("install", {});
    await sw.dispatch("activate", {});
    expect(same([...visitor.keys()], ["someone-elses-cache"]), `caches left: ${[...visitor.keys()]}`);
    expect(sw.state.unregistered, "did not unregister");
    expect(same(sw.state.navigated, [`${SCOPE}index.html`]), "did not reload the open page");
    expect(await sw.get(`${SCOPE}index.html`) === undefined, "the kill switch intercepts requests");
  },
  // Cache Storage is shared by every site on an origin: a GitHub Pages user site serves
  // user.github.io/course/week1/ and .../week2/ from one. Neither may delete the other's cache.
  async twoScopes() {
    const visitor = new Map();
    const week1 = `${ORIGIN}/course/week1/`;
    const week2 = `${ORIGIN}/course/week2/`;
    await boot(WORKER, visitor, week1).get(week1 + WASM);
    await boot(WORKER, visitor, week2).get(week2 + WASM);
    const [one, two] = [...visitor.keys()];
    expect(visitor.size === 2 && one !== two, `expected a cache per site, got ${[...visitor.keys()]}`);
    const redeployed = boot(rebuilt(WORKER), visitor, week2);
    await redeployed.dispatch("install", {});
    await redeployed.dispatch("activate", {});
    expect(same([...visitor.keys()], [one]), `week2's redeploy left ${[...visitor.keys()]}`);
    await redeployed.get(week2 + WASM);
    const retired = boot(KILL_SWITCH, visitor, week2);
    await retired.dispatch("install", {});
    await retired.dispatch("activate", {});
    expect(same([...visitor.keys()], [one]), `week2's kill switch left ${[...visitor.keys()]}`);
    const back = boot(WORKER, visitor, week1);
    await back.get(week1 + WASM);
    expect(back.fetched.length === 0, "week1 lost its cached runtime");
  },
};

try {
  if (!(scenario in scenarios)) throw new Error(`unknown scenario ${scenario}`);
  await scenarios[scenario]();
  console.log("ok");
} catch (err) {
  console.log(String(err && err.message ? err.message : err));
  process.exit(1);
}
