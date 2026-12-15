"""The camera's solid/dashed line type no longer blocks a driver's lane change.

A yellow (centre) line, a road edge or a barrier still blocks, except that the driver's own blinker may cross a
yellow line on the right when a whole lane shows beyond it (right-hand traffic has no centre line there, and the
camera reads white as yellow there at night). A navigation (ATC) lane change, which starts without the driver,
still waits for a dashed line and stops at any yellow line.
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


@pytest.mark.parametrize("lane_line_check", [0, 1])
@pytest.mark.parametrize("kind", [SOLID, DASHED])
def test_yellow_line_on_the_left_still_blocks(monkeypatch, lane_line_check, kind):
  helper = driver_lane_change(monkeypatch, lane_line_check, "left", lane_line(YELLOW, kind))
  assert not helper.lane_change_available_left
  assert helper.lane_change_state == LaneChangeState.preLaneChange


@pytest.mark.parametrize("lane_line_check", [0, 1, 2])
@pytest.mark.parametrize("kind", [SOLID, DASHED, 4])
def test_the_drivers_blinker_crosses_a_yellow_line_on_the_right(monkeypatch, lane_line_check, kind):
  """Right-hand traffic: a yellow line on the right is not a centre line. The EV6 log 261214_2125 read the white
  dashed line right of it as yellow dashed (20) or yellow DLM solid (24) on a highway at night."""
  helper = warmed_up_helper(monkeypatch, lane_line_check, "right", lane_line(YELLOW, kind))
  assert not helper.lane_change_available_right, "not without the driver's blinker"
  for _ in range(10):
    step(helper, carstate("right", lane_line(YELLOW, kind), blinker=True))
  assert helper.lane_change_available_right
  assert helper.lane_change_state == LaneChangeState.laneChangeStarting


def test_a_yellow_line_on_the_right_blocks_with_the_wheel_on_the_right(monkeypatch):
  """Driver monitoring finding the wheel on the right: likely left-hand traffic, the centre line on the right."""
  helper = warmed_up_helper(monkeypatch, 0, "right", lane_line(YELLOW, DASHED), IsRhdDetected=True)
  for _ in range(10):
    step(helper, carstate("right", lane_line(YELLOW, DASHED), blinker=True))
  assert not helper.lane_change_available_right
  assert helper.lane_change_state == LaneChangeState.preLaneChange


def test_a_yellow_line_on_the_right_blocks_without_a_lane_beyond_it(monkeypatch):
  """Room to a road edge alone is not a lane: a yellow kerb line marks no parking in Korea."""
  edge_only = SimpleNamespace(**{**vars(MODEL), "laneLines": [line(-5.4), line(-1.8), line(1.8), line(3.2)],
                                 "laneLineProbs": [0.9, 0.9, 0.9, 0.0], "roadEdges": [line(-9.0), line(4.8)]})
  monkeypatch.setattr(dh, "Params", lambda: FakeParams({"LaneLineCheck": 0}))
  helper = dh.DesireHelper()
  for _ in range(120):
    step(helper, carstate("right", lane_line(YELLOW, DASHED)), model=edge_only)
  assert helper.right.edge_available and not helper.right.lane_available
  for _ in range(10):
    step(helper, carstate("right", lane_line(YELLOW, DASHED), blinker=True), model=edge_only)
  assert not helper.lane_change_available_right
  assert helper.lane_change_state == LaneChangeState.preLaneChange


def test_a_yellow_line_on_the_right_blocks_when_the_lane_beyond_is_unsure(monkeypatch):
  """Codex 2026-12-16: wide enough by its predicted position but the outer line's probability 0."""
  unsure = SimpleNamespace(**{**vars(MODEL), "laneLineProbs": [0.9, 0.9, 0.9, 0.0], "roadEdges": [line(-9.0), line(4.8)]})
  monkeypatch.setattr(dh, "Params", lambda: FakeParams({"LaneLineCheck": 0}))
  helper = dh.DesireHelper()
  for _ in range(120):
    step(helper, carstate("right", lane_line(YELLOW, 4)), model=unsure)
  assert helper.right.lane_available and helper.right.lane_exist_count.counter < 0
  for _ in range(10):
    step(helper, carstate("right", lane_line(YELLOW, 4), blinker=True), model=unsure)
  assert not helper.lane_change_available_right
  assert helper.lane_change_state == LaneChangeState.preLaneChange


@pytest.mark.parametrize("params", [{"IsRhdDetected": True}, {"LaneChangeNeedTorque": -1}],
                         ids=["wheel on the right", "lane change by blinker off"])
def test_settings_apply_from_the_first_frames(monkeypatch, params):
  """Codex 2026-12-16: settings were read only from frame 100 (5 s), so the first seconds used the defaults."""
  monkeypatch.setattr(dh, "Params", lambda: FakeParams({"LaneLineCheck": 0, **params}))
  helper = dh.DesireHelper()
  for _ in range(25):
    step(helper, carstate("right", lane_line(YELLOW, 4)))
  for _ in range(20):
    step(helper, carstate("right", lane_line(YELLOW, 4), blinker=True))
  assert helper.lane_change_state != LaneChangeState.laneChangeStarting


@pytest.mark.parametrize("atc", ["atc right", "turn right"])
def test_navigation_stops_at_a_yellow_line_on_the_right(monkeypatch, atc):
  """Codex 2026-12-16: without the driver, a 'turn right' guidance once crossed a yellow solid (24) on its own."""
  yellow = lane_line(YELLOW, 4)
  helper = warmed_up_helper(monkeypatch, 0, "right", yellow)
  for _ in range(10):
    step(helper, carstate("right", yellow, bsd=True), atc=atc)
  for _ in range(100):
    step(helper, carstate("right", yellow), atc=atc)
  assert not helper.lane_change_available_right
  assert helper.lane_change_state != LaneChangeState.laneChangeStarting


@pytest.mark.parametrize("kind", [ROAD_EDGE, BARRIER])
def test_yellow_road_edge_or_barrier_on_the_right_still_blocks(monkeypatch, kind):
  helper = driver_lane_change(monkeypatch, 0, "right", lane_line(YELLOW, kind))
  assert not helper.lane_change_available_right
  assert helper.lane_change_state == LaneChangeState.preLaneChange


@pytest.mark.parametrize("lane_line_check", [0, 1, 2])
@pytest.mark.parametrize("kind", [ROAD_EDGE, BARRIER])
def test_road_edge_and_barrier_still_block(monkeypatch, lane_line_check, kind):
  helper = driver_lane_change(monkeypatch, lane_line_check, "left", lane_line(WHITE, kind))
  assert not helper.lane_change_available_left
  assert helper.lane_change_state == LaneChangeState.preLaneChange


def test_lane_line_check_2_lets_steering_torque_cross_yellow(monkeypatch):
  helper = driver_lane_change(monkeypatch, 2, "left", lane_line(YELLOW, SOLID))
  assert helper.lane_change_state == LaneChangeState.preLaneChange
  helper = driver_lane_change(monkeypatch, 2, "left", lane_line(YELLOW, SOLID), torque=1.0)
  assert helper.lane_change_state == LaneChangeState.laneChangeStarting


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


def test_line_allows_lane_change_ignores_solid_or_dashed():
  side = dh.SideState("right")
  for kind in range(9):
    side.update_lane_line_info(lane_line(WHITE, kind))
    assert dh.line_allows_lane_change(side) == (kind not in (ROAD_EDGE, BARRIER))
    side.update_lane_line_info(lane_line(YELLOW, kind))
    assert not dh.line_allows_lane_change(side)
    assert dh.line_allows_lane_change(side, yellow_exempt=True) == (kind not in (ROAD_EDGE, BARRIER))


def test_only_the_drivers_right_blinker_exempts_a_yellow_line():
  left, right = dh.SideState("left"), dh.SideState("right")
  left.lane_available = right.lane_available = True
  left.lane_exist_count.counter = right.lane_exist_count.counter = 10
  def cs(left, right_):
    return SimpleNamespace(leftBlinker=left, rightBlinker=right_)
  assert dh.yellow_exempt_for_driver(right, cs(False, True), False, 0)
  assert not dh.yellow_exempt_for_driver(left, cs(True, False), False, 0), "the centre line side"
  assert not dh.yellow_exempt_for_driver(right, cs(False, False), False, 0), "no blinker: navigation or carrot"
  assert not dh.yellow_exempt_for_driver(right, cs(True, True), False, 0), "hazards"
  assert not dh.yellow_exempt_for_driver(right, cs(False, True), True, 0), "wheel on the right"
  assert not dh.yellow_exempt_for_driver(right, cs(False, True), False, -1), "driver lane change off"
  right.lane_exist_count.counter = -1
  assert not dh.yellow_exempt_for_driver(right, cs(False, True), False, 0), "the lane beyond it unsure"
  right.lane_exist_count.counter = 10
  right.lane_available = False
  assert not dh.yellow_exempt_for_driver(right, cs(False, True), False, 0), "no lane beyond it"
