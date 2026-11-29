import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import vm from "node:vm";

import {
  resolveSettingChoiceLayout,
} from "../src/features/settings/choice_dialog.js";
import { createDialogController } from "../src/ui/components/dialog/dialog.js";

const root = path.resolve(import.meta.dirname, "..");
const settings = JSON.parse(fs.readFileSync(path.join(root, "..", "..", "carrot_settings.json"), "utf8"));

function settingItems(value, found = new Map()) {
  if (Array.isArray(value)) {
    value.forEach((item) => settingItems(item, found));
    return found;
  }
  if (!value || typeof value !== "object") return found;
  if (value.name && value.control === "select") found.set(value.name, value);
  Object.values(value).forEach((item) => settingItems(item, found));
  return found;
}

function navdyChoiceRenderer(language, current) {
  const source = fs.readFileSync(path.join(root, "js/pages/setting.js"), "utf8");
  const mode = settings.params.find((item) => item.name === "NavdyConnectionMode");
  const makeNode = () => ({
    hidden: true, children: [], attributes: {}, listeners: {},
    style: { removeProperty() {}, setProperty() {} },
    classList: { add() {}, remove() {}, toggle() {} },
    setAttribute(name, value) { this.attributes[name] = value; },
    set innerHTML(value) { this.html = value; this.children = []; },
    appendChild(child) { this.children.push(child); },
    addEventListener(name, callback) { this.listeners[name] = callback; },
  });
  const nodes = Object.fromEntries([
    "appDialog", "appDialogTitle", "appDialogBody", "appDialogChoices", "appDialogConfirm", "appDialogCancel",
  ].map((id) => [id, makeNode()]));
  const dialog = createDialogController({
    target: {},
    document: { getElementById: (id) => nodes[id], createElement: makeNode },
    setTimeout: (callback) => { queueMicrotask(callback); return 1; },
    requestAnimationFrame: () => 1,
    cancelAnimationFrame() {},
    createFocusTrap: () => ({ activate() {}, deactivate() {} }),
  });
  const committed = [];
  const context = vm.createContext({
    LANG: language, p: mode, name: mode.name,
    title: mode[{ ko: "title", en: "etitle", zh: "ctitle" }[language]],
    val: { dataset: { rawValue: current } },
    window: { CarrotUI: { settingsChoiceDialog: { resolveLayout: resolveSettingChoiceLayout } } },
    findSettingItemByName: (name) => ({ item: settings.params.find((item) => item.name === name) }),
    getUIText: (key, fallback) => fallback,
    escapeHtml: (text) => String(text),
    clamp: (value, min, max) => Math.max(min, Math.min(value, max)),
    openAppDialog: dialog.openAppDialog,
    commitSettingValue: async (value) => { committed.push(value); },
  });
  // Run the shipped page's choice construction/formatting and shared renderer.
  for (const [start, end] of [
    ["const SETTING_CONTROL_KINDS", "function formatSettingRangeMeta("],
    ["function getSettingOptionValues(", "function syncSettingControlState("],
    ["function normalizeSettingValue(", "async function refreshSettingHistory("],
    ["async function promptSettingChoice(", "if (toggleInput) {"],
  ]) {
    const from = source.indexOf(start);
    const to = source.indexOf(end, from);
    assert.ok(from >= 0 && to > from);
    vm.runInContext(source.slice(from, to), context);
  }
  context.controlConfig = context.getSettingControlConfig(mode);
  return { context, nodes, committed, dialog, mode };
}

test("a reviewed setting can explicitly choose its presentation", () => {
  assert.equal(resolveSettingChoiceLayout({ choice_layout: "list" }), "list");
  assert.equal(resolveSettingChoiceLayout({ choice_layout: "value-grid" }), "value-grid");
});
