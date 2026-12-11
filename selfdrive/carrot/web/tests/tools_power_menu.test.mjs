import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { POWER_ACTIONS, powerErrorMessage, powerMenuDialog, runPowerMenu } from "../src/features/tools/power_menu.js";

const text = (key, fallback) => `${key}|${fallback}`;

function harness(choice, postImpl = async () => ({ ok: true })) {
  const calls = { dialogs: [], posts: [], toasts: [], disabledDuringPost: [] };
  const button = { disabled: false };
  const deps = {
    openDialog: async (options) => {
      calls.dialogs.push(options);
      return choice;
    },
    post: async (url, body) => {
      calls.posts.push([url, body]);
      calls.disabledDuringPost.push(button.disabled);
      return postImpl(url, body);
    },
    toast: (message, options) => calls.toasts.push([message, options]),
    text,
    button,
  };
  return { calls, button, deps };
}

test("the menu offers reboot and a red power off, with cancel", () => {
  const dialog = powerMenuDialog(text);
  assert.equal(dialog.mode, "choice");
  assert.deepEqual(dialog.choices.map((c) => c.value), ["reboot", "poweroff"]);
  assert.equal(dialog.choices[1].danger, true);
  assert.equal(dialog.choices[1].className, "tools-power-off");
  assert.notEqual(dialog.choices[0].danger, true);
  assert.match(dialog.cancelLabel, /^cancel\|/);
  assert.match(dialog.title, /^tools_power\|/);
});

for (const [choice, endpoint, sentKey] of [
  ["reboot", "/api/reboot", "tools_power_reboot_sent"],
  ["poweroff", "/api/poweroff", "tools_power_off_sent"],
]) {
  test(`${choice} posts ${endpoint} once and reports it`, async () => {
    const { calls, button, deps } = harness(choice);
    assert.equal(await runPowerMenu(deps), choice);
    assert.deepEqual(calls.posts, [[endpoint, {}]]);
    assert.deepEqual(calls.disabledDuringPost, [true]);
    assert.equal(button.disabled, false);
    assert.equal(calls.toasts.length, 1);
    assert.match(calls.toasts[0][0], new RegExp(`^${sentKey}\\|`));
    assert.equal(calls.toasts[0][1].tone, "info");
  });
}

test("cancel or anything unexpected sends nothing", async () => {
  for (const choice of [null, false, "", "__proto__", "toString", "shutdown"]) {
    const { calls, deps } = harness(choice);
    assert.equal(await runPowerMenu(deps), null);
    assert.deepEqual(calls.posts, []);
    assert.deepEqual(calls.toasts, []);
  }
});

test("while engaged the server's 409 becomes a disengage-first message", async () => {
  const engaged = Object.assign(new Error("Disengage first"), { status: 409 });
  const { calls, button, deps } = harness("poweroff", async () => { throw engaged; });
  assert.equal(await runPowerMenu(deps), null);
  assert.equal(button.disabled, false);
  assert.match(calls.toasts[0][0], /^tools_power_engaged\|/);
  assert.equal(calls.toasts[0][1].tone, "error");
});

test("an unconfirmed drive state is reported apart from engaged", async () => {
  const unknown = Object.assign(new Error("Drive state unavailable"), { status: 409, errorCode: "drive_state_unknown" });
  const { calls, button, deps } = harness("reboot", async () => { throw unknown; });
  assert.equal(await runPowerMenu(deps), null);
  assert.equal(button.disabled, false);
  assert.match(calls.toasts[0][0], /^tools_power_state_unknown\|/);
  const engaged = Object.assign(new Error("Disengage first"), { status: 409, errorCode: "engaged" });
  assert.match(powerErrorMessage(engaged, text), /^tools_power_engaged\|/);
});

test("other failures show the server's error", () => {
  assert.equal(powerErrorMessage(Object.assign(new Error("params unavailable"), { status: 500 }), text), "params unavailable");
  assert.match(powerErrorMessage({}, text), /^failed\|/);
});

test("the actions are the device endpoints Settings already uses", () => {
  assert.deepEqual(Object.keys(POWER_ACTIONS), ["reboot", "poweroff"]);
  const deviceActions = readFileSync(new URL("../js/pages/setting_device_actions.js", import.meta.url), "utf8");
  for (const { endpoint } of Object.values(POWER_ACTIONS)) assert.ok(deviceActions.includes(`"${endpoint}"`), endpoint);
});

test("the button sits in the Tools title row and is bound and labelled", () => {
  const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
  const head = html.slice(html.indexOf('<header class="tools-head">'), html.indexOf("</header>", html.indexOf('<header class="tools-head">')));
  assert.match(head, /class="tools-head__top"[\s\S]*id="toolsHeadTitle"[\s\S]*id="btnToolsPower"/);
  const runtime = readFileSync(new URL("../src/features/tools/runtime.js", import.meta.url), "utf8");
  assert.match(runtime, /bindOnce\("btnToolsPower"/);
  for (const lang of ["ko", "en", "zh"]) {
    const strings = readFileSync(new URL(`../js/translations/${lang}.js`, import.meta.url), "utf8");
    for (const key of ["tools_power", "tools_power_prompt", "tools_power_reboot_sent", "tools_power_off_sent", "tools_power_engaged", "tools_power_state_unknown"]) {
      assert.match(strings, new RegExp(`\\b${key}:`), `${lang} ${key}`);
    }
  }
});
