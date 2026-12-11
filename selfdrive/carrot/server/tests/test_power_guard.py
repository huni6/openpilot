"""Reboot, power off and recalibrate poll the drive state again and refuse unless it is confirmed disengaged.

The cached live snapshot is refreshed only while a page polls /api/live_runtime, so it can be empty or minutes
old; manager stops openpilot the moment DoReboot/DoShutdown is set. Disengaged needs fresh evidence: a
selfdriveState that is not enabled, or a deviceState that is not started (selfdrived only runs while started).
"""
import asyncio
import json
import time
from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.carrot.server import app as server_app
from openpilot.selfdrive.carrot.server.features import system
from openpilot.selfdrive.carrot.server.live_runtime.services import build_service_list

NOW_NS = 10_000_000_000
SECOND = 1_000_000_000
# Exactly what the server's broker subscribes: a fake that knows other services would hide lookups that fail on device.
SUBSCRIBED = build_service_list(include_optional=server_app.REALTIME_BROKER_OPTIONAL,
                                exclude=server_app.REALTIME_BROKER_EXCLUDED)


class RecordingParams:
  def __init__(self):
    self.writes = []

  def put_bool(self, key, value):
    self.writes.append((key, value))

  def remove(self, key):
    self.writes.append(("remove", key))


def submaster(selfdrive=None, device=None):
  """selfdrive/device: (age_ns, flag) or (age_ns, flag, valid) of the latest message, or None if never received."""
  sm = NS(seen={name: False for name in SUBSCRIBED}, valid={name: False for name in SUBSCRIBED}, data={},
          logMonoTime={name: 0 for name in SUBSCRIBED})
  for name, field, latest in (("selfdriveState", "enabled", selfdrive), ("deviceState", "started", device)):
    if latest is not None:
      age_ns, flag, valid = (*latest, True)[:3]
      sm.seen[name] = True
      sm.valid[name] = valid
      sm.data[name] = NS(**{field: flag})
      sm.logMonoTime[name] = NOW_NS - age_ns
  return sm


class FakeBroker:
  """The cached snapshot always claims disengaged: the guard must not use it."""

  def __init__(self, sm, fail=False):
    self.sm = sm
    self.fail = fail
    self.polls = 0
    self.last_snapshot = {"services": {"selfdriveState": {"enabled": False}}}

  def poll(self, timeout=0):
    self.polls += 1
    if self.fail:
      raise RuntimeError("msgq down")
    return self.last_snapshot


def call(handler, monkeypatch, broker):
  params = RecordingParams()
  monkeypatch.setattr(system, "HAS_PARAMS", True)
  monkeypatch.setattr(system, "Params", lambda: params)
  monkeypatch.setattr(system, "spawn_reboot", lambda: pytest.fail("must not spawn a reboot"))
  monkeypatch.setattr(system.time, "monotonic_ns", lambda: NOW_NS)

  async def run():
    app = {"realtime_broker": broker, "realtime_broker_poll_lock": asyncio.Lock()}
    return await handler(NS(app=app))

  response = asyncio.run(run())
  return response.status, json.loads(response.body), params.writes


def test_the_server_broker_subscribes_what_the_guard_reads():
  assert set(system.ENGAGEMENT_SERVICES) <= set(SUBSCRIBED)


@pytest.mark.parametrize("handler,flag", [(system.api_reboot, "DoReboot"), (system.api_poweroff, "DoShutdown")])
@pytest.mark.parametrize("sm", [
  submaster(selfdrive=(SECOND // 20, False)),                        # onroad, disengaged
  submaster(selfdrive=(SECOND // 20, False), device=(0, True)),
  submaster(device=(SECOND // 2, False)),                            # offroad: selfdrived not running
  submaster(selfdrive=(60 * SECOND, True), device=(SECOND // 2, False)),  # an old enabled message from the last drive
  submaster(selfdrive=(SECOND // 20, False, False), device=(0, False)),  # driver camera preview, offroad
])
def test_fresh_disengaged_evidence_is_allowed_after_a_new_poll(monkeypatch, handler, flag, sm):
  broker = FakeBroker(sm)
  status, body, writes = call(handler, monkeypatch, broker)
  assert (status, body) == (200, {"ok": True})
  assert writes == [(flag, True)]
  assert broker.polls == 1


@pytest.mark.parametrize("handler", [system.api_reboot, system.api_poweroff, system.api_recalibrate])
@pytest.mark.parametrize("broker,code", [
  (FakeBroker(submaster(selfdrive=(0, True))), "engaged"),
  (FakeBroker(submaster(selfdrive=(0, True), device=(0, False))), "engaged"),
  # Stale or missing evidence: the cached snapshot says disengaged but cannot be trusted.
  (FakeBroker(submaster(selfdrive=(7 * SECOND, False))), "drive_state_unknown"),
  (FakeBroker(submaster(selfdrive=(7 * SECOND, False), device=(0, True))), "drive_state_unknown"),
  (FakeBroker(submaster(device=(5 * SECOND, False))), "drive_state_unknown"),
  # Invalid messages are not evidence (valid=False is the default; the driver camera preview publishes such).
  (FakeBroker(submaster(selfdrive=(0, False, False), device=(0, True))), "drive_state_unknown"),
  (FakeBroker(submaster(device=(0, False, False))), "drive_state_unknown"),
  # An offroad report older than the last drive state seen says nothing about what happened since.
  (FakeBroker(submaster(selfdrive=(11 * SECOND // 10, True), device=(18 * SECOND // 10, False))), "drive_state_unknown"),
  (FakeBroker(submaster()), "drive_state_unknown"),
  (FakeBroker(submaster(selfdrive=(0, False)), fail=True), "drive_state_unknown"),
  (None, "drive_state_unknown"),
])
def test_engaged_or_unconfirmed_is_refused_and_writes_nothing(monkeypatch, handler, broker, code):
  status, body, writes = call(handler, monkeypatch, broker)
  assert status == 409
  assert body["ok"] is False and body["error_code"] == code
  assert writes == []


def test_message_clock_matches_the_publisher():
  # selfdrived and hardwared stamp logMonoTime with time.monotonic(); the guard compares it with time.monotonic_ns().
  from cereal import messaging
  msg = messaging.new_message("deviceState")
  assert abs(time.monotonic_ns() - msg.logMonoTime) < SECOND


class _Sock:
  def __init__(self):
    self.latest = None

  def receive(self, non_blocking=False):
    data, self.latest = self.latest, None
    return data


class _Poller:
  def __init__(self):
    self.socks = []

  def registerSocket(self, sock):
    self.socks.append(sock)

  def poll(self, timeout):
    return [s for s in self.socks if s.latest is not None]


def message(messaging, service, age_s, valid=True, **fields):
  msg = messaging.new_message(service, valid=valid)
  for key, value in fields.items():
    setattr(getattr(msg, service), key, value)
  msg.logMonoTime = time.monotonic_ns() - int(age_s * SECOND)
  return msg.to_bytes()


# Each case is a list of deliveries; the broker polls after each, the last one inside the request.
REAL_CASES = {
  "onroad disengaged": ([{"deviceState": (0.2, dict(started=True)), "selfdriveState": (0.01, dict(enabled=False))}], 200),
  "onroad engaged": ([{"deviceState": (0.2, dict(started=True)), "selfdriveState": (0.01, dict(enabled=True))}], 409),
  "offroad": ([{"deviceState": (0.2, dict(started=False))}], 200),
  "offroad after an old engaged drive state": ([{"selfdriveState": (60, dict(enabled=True))},
                                                {"deviceState": (0.1, dict(started=False))}], 200),
  "invalid selfdriveState after engaged": ([{"deviceState": (0.2, dict(started=True)), "selfdriveState": (0.01, dict(enabled=True))},
                                            {"selfdriveState": (0.01, dict(valid=False))}], 409),
  "invalid deviceState only": ([{"deviceState": (0.2, dict(started=False, valid=False))}], 409),
  "offroad older than the last engaged state": ([{"deviceState": (1.8, dict(started=False)), "selfdriveState": (1.1, dict(enabled=True))}], 409),
}


@pytest.mark.parametrize("case", REAL_CASES)
def test_real_broker_and_submaster_with_the_server_subscription(monkeypatch, case):
  deliveries, status = REAL_CASES[case]
  from openpilot.selfdrive.carrot.server.live_runtime import broker as broker_module
  messaging = broker_module.messaging  # the module the broker builds its SubMaster from
  socks = {}

  def sub_sock(endpoint, poller=None, addr="127.0.0.1", conflate=False, timeout=None):
    sock = socks[endpoint] = _Sock()
    if poller is not None:
      poller.registerSocket(sock)
    return sock

  monkeypatch.setattr(messaging, "sub_sock", sub_sock)
  monkeypatch.setattr(messaging, "Poller", _Poller)
  monkeypatch.setattr(broker_module, "Params", None)
  broker = broker_module.RealtimeBroker(repo_flavor="c3", include_optional=server_app.REALTIME_BROKER_OPTIONAL,
                                        exclude_services=server_app.REALTIME_BROKER_EXCLUDED)

  def deliver(batch):
    for service, (age_s, fields) in batch.items():
      fields = dict(fields)
      valid = fields.pop("valid", True)
      socks[service].latest = message(messaging, service, age_s, valid=valid, **fields)

  for batch in deliveries[:-1]:
    deliver(batch)
    broker.poll(0)
  deliver(deliveries[-1])

  params = RecordingParams()
  monkeypatch.setattr(system, "HAS_PARAMS", True)
  monkeypatch.setattr(system, "Params", lambda: params)

  async def run():
    return await system.api_reboot(NS(app={"realtime_broker": broker, "realtime_broker_poll_lock": asyncio.Lock()}))

  response = asyncio.run(run())
  assert response.status == status
  assert params.writes == ([("DoReboot", True)] if status == 200 else [])
