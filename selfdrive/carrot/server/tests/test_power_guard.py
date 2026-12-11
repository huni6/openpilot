"""Reboot, power off and recalibrate read the drive state again and refuse unless it is confirmed disengaged.

The cached live snapshot is refreshed only while a page polls /api/live_runtime, so it can be empty or
minutes old; manager stops openpilot the moment DoReboot/DoShutdown is set.
"""
import asyncio
import json
import time
from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.carrot.server.features import system

NOW_NS = 10_000_000_000


class FakeParams:
  def __init__(self, onroad):
    self.onroad = onroad
    self.writes = []

  def get_bool(self, key):
    assert key == "IsOnroad"
    if isinstance(self.onroad, Exception):
      raise self.onroad
    return self.onroad

  def put_bool(self, key, value):
    self.writes.append((key, value))

  def remove(self, key):
    self.writes.append(("remove", key))


def submaster(*, seen=True, enabled=False, age_ns=0, controls_enabled=False, controls_seen=False):
  return NS(
    seen={"selfdriveState": seen, "controlsState": controls_seen},
    data={"selfdriveState": NS(enabled=enabled), "controlsState": NS(enabled=controls_enabled)},
    logMonoTime={"selfdriveState": NOW_NS - age_ns, "controlsState": NOW_NS},
  )


class FakeBroker:
  """The cached snapshot always claims disengaged: the guard must not use it."""

  def __init__(self, sm, fail=False):
    self.sm = sm
    self.fail = fail
    self.polls = 0
    self.last_snapshot = {"services": {"selfdriveState": {"enabled": False}, "controlsState": {"enabled": False}}}

  def poll(self, timeout=0):
    self.polls += 1
    if self.fail:
      raise RuntimeError("msgq down")
    return self.last_snapshot


def call(handler, monkeypatch, *, onroad, broker):
  params = FakeParams(onroad)
  monkeypatch.setattr(system, "HAS_PARAMS", True)
  monkeypatch.setattr(system, "Params", lambda: params)
  monkeypatch.setattr(system, "spawn_reboot", lambda: pytest.fail("must not spawn a reboot"))
  monkeypatch.setattr(system.time, "monotonic_ns", lambda: NOW_NS)

  async def run():
    app = {"realtime_broker": broker, "realtime_broker_poll_lock": asyncio.Lock()}
    return await handler(NS(app=app))

  response = asyncio.run(run())
  return response.status, json.loads(response.body), params.writes


@pytest.mark.parametrize("handler,flag", [(system.api_reboot, "DoReboot"), (system.api_poweroff, "DoShutdown")])
def test_offroad_is_allowed_without_a_drive_state(monkeypatch, handler, flag):
  status, body, writes = call(handler, monkeypatch, onroad=False, broker=None)
  assert (status, body) == (200, {"ok": True})
  assert writes == [(flag, True)]


@pytest.mark.parametrize("handler,flag", [(system.api_reboot, "DoReboot"), (system.api_poweroff, "DoShutdown")])
def test_onroad_fresh_disengaged_is_allowed_after_a_new_poll(monkeypatch, handler, flag):
  broker = FakeBroker(submaster(age_ns=50_000_000))
  status, body, writes = call(handler, monkeypatch, onroad=True, broker=broker)
  assert (status, body) == (200, {"ok": True})
  assert writes == [(flag, True)]
  assert broker.polls == 1


@pytest.mark.parametrize("handler", [system.api_reboot, system.api_poweroff, system.api_recalibrate])
@pytest.mark.parametrize("onroad,broker,code", [
  (True, FakeBroker(submaster(enabled=True)), "engaged"),
  (True, FakeBroker(submaster(controls_seen=True, controls_enabled=True)), "engaged"),
  # An old "enabled" message still counts: fail closed.
  (True, FakeBroker(submaster(enabled=True, age_ns=60_000_000_000)), "engaged"),
  # Stale or never received: the cached snapshot says disengaged but cannot be trusted.
  (True, FakeBroker(submaster(age_ns=7_000_000_000)), "drive_state_unknown"),
  (True, FakeBroker(submaster(seen=False)), "drive_state_unknown"),
  (True, FakeBroker(submaster(), fail=True), "drive_state_unknown"),
  (True, None, "drive_state_unknown"),
  # IsOnroad unreadable is treated as onroad.
  (RuntimeError("params"), None, "drive_state_unknown"),
])
def test_engaged_or_unconfirmed_is_refused_and_writes_nothing(monkeypatch, handler, onroad, broker, code):
  status, body, writes = call(handler, monkeypatch, onroad=onroad, broker=broker)
  assert status == 409
  assert body["ok"] is False and body["error_code"] == code
  assert writes == []


def test_message_clock_matches_the_publisher():
  # selfdrived stamps logMonoTime with time.monotonic(); the guard compares it with time.monotonic_ns().
  from cereal import messaging
  msg = messaging.new_message("selfdriveState")
  assert abs(time.monotonic_ns() - msg.logMonoTime) < 1_000_000_000
