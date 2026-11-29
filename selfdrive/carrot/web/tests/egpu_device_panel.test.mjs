import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const read = (path) => readFileSync(new URL(`../${path}`, import.meta.url), "utf8");

test("the eGPU model panel is wired into the device tab before its binder", () => {
  const html = read("index.html");
  assert.ok(html.indexOf("/js/pages/egpu.js") > 0);
  assert.ok(html.indexOf("/js/pages/egpu.js") < html.indexOf("/js/pages/setting_device_actions.js"));
  assert.match(read("js/pages/setting_device_config.js"), /id: "Egpu", labelKey: "device_group_egpu"/);
  assert.match(read("js/pages/setting_device.js"), /groupId === "Egpu"\) return renderEgpuPanel\(\)/);
  assert.match(read("js/pages/setting_device_actions.js"), /#egpuPanel"\)\) bindEgpuPanel\(container\)/);
  for (const lang of ["ko", "en", "zh"]) assert.match(read(`js/translations/${lang}.js`), /device_group_egpu: "/);
  assert.match(read("css/pages/remote_support.css"), /#egpuPanel \[hidden\] \{ display: none !important; \}/);
});

test("the Traverse-only My Traverse key panel is not shipped on this branch", () => {
  assert.doesNotMatch(read("index.html"), /wayon_key\.js/);
  assert.doesNotMatch(read("js/pages/setting_device_config.js"), /WayonKey/);
});

function panelContext() {
  const elements = new Map();
  const element = (id) => {
    if (!elements.has(id)) elements.set(id, {
      id, textContent: "", value: "", disabled: false, style: {}, dataset: {},
      replaceChildren(...children) { this.children = children; },
    });
    return elements.get(id);
  };
  const context = vm.createContext({
    document: {
      hidden: false, addEventListener() {}, getElementById: element,
      createElement: () => ({ value: "", textContent: "" }),
    },
    CURRENT_PAGE: "setting",
    CURRENT_SETTING_TAB: "device",
    CURRENT_DEVICE_GROUP: "Egpu",
    setTimeout: () => 0,
    clearTimeout() {},
  });
  element("egpuPanel");
  vm.runInContext(read("js/pages/egpu.js"), context);
  return { context, element };
}

test("the library list and the next-boot choice come from the eGPU status", () => {
  const { context, element } = panelContext();
  context.updateEgpuPanel({
    available: true,
    active: false,
    state: "installed",
    display_name: "N16",
    library: {
      models: [{ id: "n16", name: "N16" }, { id: "vega", name: "Vega" }],
      selected: "vega",
      effective: "n16",
      effective_name: "N16",
      reboot_required: true,
    },
  });
  const select = element("egpuModelSelect");
  assert.deepEqual(select.children.map((option) => option.value), ["n16", "vega"]);
  assert.equal(select.value, "vega");
  assert.equal(element("egpuEffective").textContent, "N16");
  assert.match(element("egpuOperation").textContent, /다음 부팅: Vega/);
  assert.equal(element("egpuBadge").textContent, "설치됨 · 다음 시동부터 사용");
});

test("a blocked model offers the retry only when the server allows it", () => {
  const { context, element } = panelContext();
  const blocked = { available: true, state: "error", error_code: "rejected", rejection: { blocked: true, can_request: false } };
  context.updateEgpuPanel(blocked);
  assert.equal(element("egpuRetry").style.display, "none");
  assert.equal(element("egpuDiagnostics").style.display, "");
  context.updateEgpuPanel({ ...blocked, rejection: { blocked: true, can_request: true } });
  assert.equal(element("egpuRetry").style.display, "");
});
