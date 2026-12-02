import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

// After a git pull without a reboot, carrot_server still runs the code it loaded at boot and
// this page cannot load against it. index.html's inline guard must cover the page with a
// reboot prompt then, using only what the old server can provide (POST /api/reboot).
const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
const guard = html.match(/<script id="carrotStaleServerGuard">([\s\S]*?)<\/script>/)[1];

function element(tag) {
  return {
    tag, id: "", textContent: "", type: "", disabled: false, onclick: null, style: {}, attributes: {},
    children: [], parentNode: null,
    setAttribute(name, value) { this.attributes[name] = value; },
    appendChild(child) { child.parentNode = this; this.children.push(child); return child; },
    removeChild(child) { this.children = this.children.filter((item) => item !== child); child.parentNode = null; },
  };
}

function find(node, predicate) {
  if (predicate(node)) return node;
  for (const child of node.children || []) {
    const found = find(child, predicate);
    if (found) return found;
  }
  return null;
}

function runGuard({ bootstrap, pathname = "/", language = "ko-KR", responses = [] } = {}) {
  const body = element("body");
  const requests = [];
  const queue = [...responses];
  const context = vm.createContext({
    window: { __CARROT_BOOTSTRAP__: bootstrap, location: { pathname } },
    navigator: { language },
    document: {
      body,
      createElement: element,
      getElementById: (id) => find(body, (node) => node.id === id),
      addEventListener() { throw new Error("body already exists in these tests"); },
    },
    fetch: (url, options = {}) => {
      requests.push(`${options.method || "GET"} ${url}`);
      const next = queue.shift() || { status: 200, data: { ok: true } };
      return Promise.resolve({ status: next.status, json: () => Promise.resolve(next.data) });
    },
  });
  vm.runInContext(guard, context);
  const overlay = find(body, (node) => node.id === "carrotStaleServer");
  return { context, body, overlay, requests };
}

const textOf = (overlay, tag) => find(overlay, (node) => node.tag === tag)?.textContent;
const buttons = (overlay) => overlay.children[0].children.filter((node) => node.tag === "button");
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

test("an old server (bootstrap without codeHead) gets the reboot prompt", () => {
  const { overlay, context } = runGuard({ bootstrap: { webSettings: { start_page: "last" } } });
  assert.ok(overlay);
  assert.equal(textOf(overlay, "h1"), "콤마를 재부팅해야 합니다");
  assert.equal(context.window.__CARROT_STALE_SERVER__, true);
});

test("a current server with the same commit on disk opens normally", () => {
  const { overlay } = runGuard({ bootstrap: { codeHead: "abc", diskHead: "abc" } });
  assert.equal(overlay, null);
});

test("a pull that changed the commit on disk without a reboot gets the prompt", () => {
  const { overlay } = runGuard({ bootstrap: { codeHead: "abc", diskHead: "def" } });
  assert.ok(overlay);
});

test("a bootstrap missing either commit key is an old server", () => {
  assert.ok(runGuard({ bootstrap: { codeHead: "abc" } }).overlay);
  assert.ok(runGuard({ bootstrap: { diskHead: "abc" } }).overlay);
});

test("an unreadable commit never blocks the page", () => {
  assert.equal(runGuard({ bootstrap: { codeHead: "", diskHead: "def" } }).overlay, null);
  assert.equal(runGuard({ bootstrap: { codeHead: "abc", diskHead: "" } }).overlay, null);
});

test("no bootstrap means an old server on / but the raw file on /index.html", () => {
  assert.ok(runGuard({ bootstrap: undefined, pathname: "/" }).overlay);
  assert.equal(runGuard({ bootstrap: undefined, pathname: "/index.html" }).overlay, null);
});

test("the prompt follows the web or device language", () => {
  const english = runGuard({ bootstrap: { webSettings: { web_language: "en" } } }).overlay;
  assert.equal(textOf(english, "h1"), "Reboot the comma device");
  const chinese = runGuard({ bootstrap: { webSettings: { web_language: "" }, deviceLanguage: "main_zh-CHS" } }).overlay;
  assert.equal(textOf(chinese, "h1"), "需要重启设备");
});

const OFFROAD = { status: 200, data: { ok: true, values: { IsOffroad: true, IsOnroad: false } } };
const PARAMS_REQUEST = "GET /api/params_bulk?names=IsOffroad,IsOnroad";
const statusText = (overlay) => overlay.children[0].children[3].textContent;
const flush = async () => { for (let i = 0; i < 5; i += 1) await settle(); };

test("with the ignition confirmed off, reboot asks the server to reboot", async () => {
  const { overlay, requests } = runGuard({ bootstrap: {}, responses: [OFFROAD, { status: 200, data: { ok: true } }] });
  const [reboot] = buttons(overlay);
  reboot.onclick();
  assert.equal(reboot.disabled, true);
  await flush();
  assert.deepEqual(requests, [PARAMS_REQUEST, "POST /api/reboot"]);
  assert.match(statusText(overlay), /재부팅을 요청했습니다/);
  assert.equal(reboot.disabled, true);
});

test("params answered as strings or numbers count too", async () => {
  const offroad = { status: 200, data: { ok: true, values: { IsOffroad: "1", IsOnroad: 0 } } };
  const { overlay, requests } = runGuard({ bootstrap: {}, responses: [offroad, { status: 200, data: { ok: true } }] });
  buttons(overlay)[0].onclick();
  await flush();
  assert.deepEqual(requests, [PARAMS_REQUEST, "POST /api/reboot"]);
});

test("ignition on or unknown never sends a reboot", async () => {
  const cases = [
    { ok: true, values: { IsOffroad: false, IsOnroad: true } },
    { ok: true, values: { IsOffroad: 0, IsOnroad: 0 } }, // a failed Params read falls back to 0
    { ok: true, values: {} },
    { ok: false },
  ];
  for (const data of cases) {
    const { overlay, requests } = runGuard({ bootstrap: {}, responses: [{ status: 200, data }] });
    const [reboot] = buttons(overlay);
    reboot.onclick();
    await flush();
    assert.deepEqual(requests, [PARAMS_REQUEST], JSON.stringify(data));
    assert.match(statusText(overlay), /시동이 켜져 있거나/);
    assert.equal(reboot.disabled, false);
  }
});

test("an engaged car is refused by the server and the button comes back", async () => {
  const { overlay } = runGuard({ bootstrap: {}, responses: [OFFROAD, { status: 409, data: { ok: false } }] });
  const [reboot] = buttons(overlay);
  reboot.onclick();
  await flush();
  assert.match(statusText(overlay), /인게이지 중에는/);
  assert.equal(reboot.disabled, false);
});

test("open anyway removes the prompt", () => {
  const { overlay, body } = runGuard({ bootstrap: {} });
  const [, dismiss] = buttons(overlay);
  dismiss.onclick();
  assert.equal(find(body, (node) => node.id === "carrotStaleServer"), null);
});
