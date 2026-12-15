"""The camera's line colour and type do not block the driver's own blinker (2026-12-16).

Only a road edge or a barrier still blocks it. A navigation (ATC) lane change, which starts without the
driver, still waits for a dashed line and stops at a yellow line.
"""
from types import SimpleNamespace

import pytest

from openpilot.selfdrive.controls.lib import desire_helper as dh
from openpilot.selfdrive.controls.lib.desire_lib.constants import LaneChangeState
from openpilot.selfdrive.modeld.constants import ModelConstants

DASHED, SOLID, ROAD_EDGE, BARRIER = 0, 1, 3, 8
WHITE, YELLOW = 1, 2


def lane_line(color, kind):
  return color * 10 + kind


class FakeParams:
  def __init__(self, values):
    self.values = values

  def get_int(self, key):
    return int(self.values.get(key, 0))

  def get_float(self, key):
    return float(self.values.get(key, 0))

  def get_bool(self, key):
    return bool(self.values.get(key, False))


def line(y):
  return SimpleNamespace(y=[y] * len(ModelConstants.T_IDXS))


MODEL = SimpleNamespace(
  laneLines=[line(-5.4), line(-1.8), line(1.8), line(5.4)],
  laneLineProbs=[0.9, 0.9, 0.9, 0.9],
  roadEdges=[line(-9.0), line(9.0)],
  meta=SimpleNamespace(desireState=[0.0] * 8),
  orientationRate=SimpleNamespace(z=[0.0] * len(ModelConstants.T_IDXS)),
  velocity=SimpleNamespace(t=list(ModelConstants.T_IDXS), x=[25.0] * len(ModelConstants.T_IDXS)),
)
RADAR = SimpleNamespace(leadLeft=SimpleNamespace(status=False), leadRight=SimpleNamespace(status=False))


def carstate(side, side_line, *, blinker=False, torque=0.0, bsd=False):
  other = "right" if side == "left" else "left"
  cs = SimpleNamespace(
    vEgo=25.0, aEgo=0.0, steeringAngleDeg=0.0,
    # Positive torque steers left; push towards the side being changed into.
    steeringTorque=torque if side == "left" else -torque, steeringPressed=torque != 0.0,
    trailerConnected=False,
  )
  setattr(cs, f"{side}LaneLine", side_line)
  setattr(cs, f"{other}LaneLine", lane_line(WHITE, DASHED))
  setattr(cs, f"{side}Blinker", blinker)
  setattr(cs, f"{other}Blinker", False)
  setattr(cs, f"{side}Blindspot", bsd)
  setattr(cs, f"{other}Blindspot", False)
  return cs


def carrot(atc=""):
  return SimpleNamespace(atcType=atc, carrotCmdIndex=0, carrotCmd="", carrotArg="")


def step(helper, cs, atc="", model=MODEL):
  helper.update(cs, model, True, 1.0, carrot(atc), RADAR)


def warmed_up_helper(monkeypatch, lane_line_check, side, side_line, **params):
  monkeypatch.setattr(dh, "Params", lambda: FakeParams({"LaneLineCheck": lane_line_check, **params}))
  helper = dh.DesireHelper()
  # Long enough for the 100-frame param refresh and the lane-geometry counters.
  for _ in range(120):
    step(helper, carstate(side, side_line))
  assert helper.laneLineCheck == lane_line_check
  return helper


def driver_lane_change(monkeypatch, lane_line_check, side, side_line, torque=0.0):
  helper = warmed_up_helper(monkeypatch, lane_line_check, side, side_line)
  for _ in range(10):
    step(helper, carstate(side, side_line, blinker=True, torque=torque))
  return helper


@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("lane_line_check", [0, 1, 2])
@pytest.mark.parametrize("kind", [SOLID, DASHED])
def test_white_line_type_never_blocks_the_driver(monkeypatch, side, lane_line_check, kind):
  helper = driver_lane_change(monkeypatch, lane_line_check, side, lane_line(WHITE, kind))
  assert getattr(helper, f"lane_change_available_{side}")
  assert helper.lane_change_state == LaneChangeState.laneChangeStarting


@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("lane_line_check", [0, 1, 2])
@pytest.mark.parametrize("kind", [SOLID, DASHED, 4])
def test_the_drivers_blinker_crosses_a_yellow_line(monkeypatch, side, lane_line_check, kind):
  """The EV6 log 261214_2125 read the white dashed line right of it as yellow dashed (20) or yellow DLM solid (24)
  on a highway at night, and two right blinkers came to nothing."""
  helper = warmed_up_helper(monkeypatch, lane_line_check, side, lane_line(YELLOW, kind))
  assert not getattr(helper, f"lane_change_available_{side}"), "not without the driver's blinker"
  for _ in range(10):
    step(helper, carstate(side, lane_line(YELLOW, kind), blinker=True))
  assert getattr(helper, f"lane_change_available_{side}")
  assert helper.lane_change_state == LaneChangeState.laneChangeStarting


def test_lane_change_by_blinker_off_applies_from_the_first_frames(monkeypatch):
  """Codex 2026-12-16: settings were read only from frame 100 (5 s), so the first seconds used the defaults."""
  monkeypatch.setattr(dh, "Params", lambda: FakeParams({"LaneLineCheck": 0, "LaneChangeNeedTorque": -1}))
  helper = dh.DesireHelper()
  for _ in range(25):
    step(helper, carstate("right", lane_line(YELLOW, 4)))
  for _ in range(20):
    step(helper, carstate("right", lane_line(YELLOW, 4), blinker=True))
  assert helper.lane_change_state != LaneChangeState.laneChangeStarting


@pytest.mark.parametrize("atc", ["atc right", "turn right"])
def test_navigation_stops_at_a_yellow_line(monkeypatch, atc):
  """Codex 2026-12-16: without the driver, a 'turn right' guidance once crossed a yellow solid (24) on its own."""
  yellow = lane_line(YELLOW, 4)
  helper = warmed_up_helper(monkeypatch, 0, "right", yellow)
  for _ in range(10):
    step(helper, carstate("right", yellow, bsd=True), atc=atc)
  for _ in range(100):
    step(helper, carstate("right", yellow), atc=atc)
  assert not helper.lane_change_available_right
  assert helper.lane_change_state != LaneChangeState.laneChangeStarting


@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("lane_line_check", [0, 1, 2])
@pytest.mark.parametrize("color", [WHITE, YELLOW])
@pytest.mark.parametrize("kind", [ROAD_EDGE, BARRIER])
def test_road_edge_and_barrier_still_block(monkeypatch, side, lane_line_check, color, kind):
  helper = driver_lane_change(monkeypatch, lane_line_check, side, lane_line(color, kind))
  assert not getattr(helper, f"lane_change_available_{side}")
  assert helper.lane_change_state == LaneChangeState.preLaneChange


@pytest.mark.parametrize("lane_line_check", [0, 2])
def test_lane_line_check_2_lets_steering_torque_take_navigation_over_yellow(monkeypatch, lane_line_check):
  yellow = lane_line(YELLOW, SOLID)
  helper = warmed_up_helper(monkeypatch, lane_line_check, "right", yellow)
  for _ in range(20):
    step(helper, carstate("right", yellow), atc="atc right")
  assert helper.lane_change_state == LaneChangeState.preLaneChange
  for _ in range(10):
    step(helper, carstate("right", yellow, torque=1.0), atc="atc right")
  started = helper.lane_change_state == LaneChangeState.laneChangeStarting
  assert started == (lane_line_check == 2)


@pytest.mark.parametrize("lane_line_check", [0, 1, 2])
def test_navigation_lane_change_still_waits_for_a_dashed_line(monkeypatch, lane_line_check):
  solid, dashed = lane_line(WHITE, SOLID), lane_line(WHITE, DASHED)
  helper = warmed_up_helper(monkeypatch, lane_line_check, "right", solid)
  for _ in range(10):
    step(helper, carstate("right", solid, bsd=True), atc="atc right")
  assert helper.lane_change_state == LaneChangeState.preLaneChange
  # The blind-spot car clears (2 s hold) but the line is still solid: no start without the driver.
  for _ in range(60):
    step(helper, carstate("right", solid), atc="atc right")
  assert helper.right.bsd_hold_counter == 0
  assert helper.lane_change_state == LaneChangeState.preLaneChange
  # The line turns dashed: the navigation lane change starts on its own.
  step(helper, carstate("right", dashed), atc="atc right")
  assert helper.lane_change_state == LaneChangeState.laneChangeStarting


def test_line_allows_lane_change():
  side = dh.SideState("right")
  for kind in range(9):
    boundary = kind in (ROAD_EDGE, BARRIER)
    side.update_lane_line_info(lane_line(WHITE, kind))
    assert dh.line_allows_lane_change(side) == (not boundary)
    side.update_lane_line_info(lane_line(YELLOW, kind))
    assert not dh.line_allows_lane_change(side)
    assert dh.line_allows_lane_change(side, drivers_blinker=True) == (not boundary)


def test_drivers_blinker_towards():
  left, right = dh.SideState("left"), dh.SideState("right")
  assert dh.drivers_blinker_towards(right, dh.BLINKER_RIGHT, 0)
  assert dh.drivers_blinker_towards(left, dh.BLINKER_LEFT, 0)
  assert not dh.drivers_blinker_towards(left, dh.BLINKER_RIGHT, 0), "the other side"
  assert not dh.drivers_blinker_towards(right, dh.BLINKER_NONE, 0), "no blinker: navigation or carrot"
  assert not dh.drivers_blinker_towards(right, dh.BLINKER_NOT_DRIVERS, 0), "came on during a lane change"
  assert not dh.drivers_blinker_towards(right, dh.BLINKER_RIGHT, -1), "lane change by blinker off"


def test_next_blinker_owner():
  def cs(left_on, right_on):
    return SimpleNamespace(leftBlinker=left_on, rightBlinker=right_on)
  nxt = dh.next_blinker_owner
  assert nxt(dh.BLINKER_NONE, cs(False, True), True) == dh.BLINKER_RIGHT
  assert nxt(dh.BLINKER_NONE, cs(False, True), False) == dh.BLINKER_NOT_DRIVERS, "openpilot's lamp read back"
  assert nxt(dh.BLINKER_NOT_DRIVERS, cs(False, True), True) == dh.BLINKER_NOT_DRIVERS, "until it goes off"
  assert nxt(dh.BLINKER_RIGHT, cs(True, False), False) == dh.BLINKER_LEFT, "the driver switched sides"
  assert nxt(dh.BLINKER_RIGHT, cs(True, True), False) == dh.BLINKER_NONE, "hazards"
  assert nxt(dh.BLINKER_RIGHT, cs(False, False), False) == dh.BLINKER_NONE


@pytest.mark.parametrize("request_", ["turn left", "carrot"])
def test_openpilots_own_blinker_read_back_does_not_cross_yellow(monkeypatch, request_):
  """Codex 2026-12-16: with ENABLE_BLINKERS openpilot lights the lamp during its own lane change and carState reads it
  back; that is not the driver asking."""
  yellow = lane_line(YELLOW, 4)
  # A road edge 3.7 m off: a 'turn left' there is taken as a lane change (maneuver_classifier).
  near_edge = SimpleNamespace(**{**vars(MODEL), "roadEdges": [line(-5.5), line(9.0)]})
  helper = warmed_up_helper(monkeypatch, 0, "left", yellow)
  lamp = False
  for _ in range(30):
    cmd = carrot("turn left" if request_ == "turn left" else "")
    if request_ == "carrot":
      cmd.carrotCmdIndex, cmd.carrotCmd, cmd.carrotArg = 1, "LANECHANGE", "LEFT"
    helper.update(carstate("left", yellow, blinker=lamp), near_edge, True, 1.0, cmd, RADAR)
    lamp = helper.lane_change_state != LaneChangeState.off and helper.lane_change_direction == dh.LaneChangeDirection.left
    assert helper.lane_change_state != LaneChangeState.laneChangeStarting


def test_switching_blinker_sides_onto_yellow_still_waits_the_delay(monkeypatch):
  """Codex 2026-12-16: right then straight to left (no frame between) started at once, skipping LaneChangeDelay."""
  yellow = lane_line(YELLOW, 4)
  monkeypatch.setattr(dh, "Params", lambda: FakeParams({"LaneLineCheck": 0, "LaneChangeDelay": 5}))
  helper = dh.DesireHelper()
  for _ in range(25):
    step(helper, carstate("left", yellow))
  cs = carstate("left", yellow)
  cs.rightBlinker = True
  step(helper, cs)
  frames = 0
  while helper.lane_change_state != LaneChangeState.laneChangeStarting and frames < 40:
    step(helper, carstate("left", yellow, blinker=True))
    frames += 1
  assert helper.lane_change_state == LaneChangeState.laneChangeStarting
  assert frames * dh.DT_MDL >= 0.5 - 1e-6
