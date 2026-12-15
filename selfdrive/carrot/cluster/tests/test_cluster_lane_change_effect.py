"""ClusterHudLaneChangeEffect: what layout 3 (display mode 3) draws on the signalled side. 0 the ambient curtain,
1 the design's shooting star (a glowing head with a tail and sparks along the top edge).
ClusterHudLaneChangeEffectTrigger: when. 0 a turn signal, 1 openpilot's lane change (the default), 2 both, a turn
signal white and openpilot's lane change in ClusterHudLaneChangeColor's colour (0 yellow, 1 blue, 2 orange)."""
import json
import os
import sys
from dataclasses import replace
from pathlib import Path

import pytest

BUNDLE = Path(__file__).resolve().parents[1]
ROOT = BUNDLE.parents[2]
if str(BUNDLE) not in sys.path:
  sys.path.insert(0, str(BUNDLE))

import cluster_layout3 as L3
from cluster_config import (CLUSTER_LANE_CHANGE_COLOR_PARAM, CLUSTER_LANE_CHANGE_EFFECT_PARAM,
                            CLUSTER_LANE_CHANGE_EFFECT_SHOOTING_STAR, CLUSTER_LANE_CHANGE_TRIGGER_PARAM,
                            normalize_cluster_lane_change_color, normalize_cluster_lane_change_effect,
                            normalize_cluster_lane_change_trigger)
from cluster_models import SimulatorInput
from cluster_simulator import ClusterSimulator

STAR = CLUSTER_LANE_CHANGE_EFFECT_SHOOTING_STAR
MID = L3.DESIGN_W * 0.5
WHITE, YELLOW = L3.LANE_CHANGE, L3.LANE_CHANGE_YELLOW


def base_state(**changes):
  quiet = {"event_text": "", "cruise_display_state": "off", "lfa_active": False, "left_signal": False,
           "right_signal": False, "left_blindspot": False, "right_blindspot": False, "lane_change": None,
           "safety_sign_type": None, "safety_sign_distance_m": None, "safety_sign_limit_kph": None,
           "phone_media": None}
  quiet.update(changes)
  return replace(ClusterSimulator().update(SimulatorInput(), 0.05), **quiet)


LEFT = {"lane_change": "left", "lane_change_phase": "changing", "left_signal": True}    # openpilot changing lanes
WAITING = {"lane_change": "left", "lane_change_phase": "preparing", "left_signal": True}  # its signal, not yet moving
SIGNAL = {"left_signal": True}                                                            # the driver's signal
RIGHT = {"lane_change": "right", "lane_change_phase": "changing", "right_signal": True}


def run(animator, state, seconds, fps, start=100.0):
  """Frames at fps for seconds; returns the views."""
  views = []
  for i in range(int(round(seconds * fps)) + 1):
    views.append(animator.update(state, start + i / fps))
  return views


def test_the_setting_normalizes_to_ambient_or_shooting_star():
  assert L3.LANE_EFFECT_AMBIENT == 0 and L3.LANE_EFFECT_SHOOTING_STAR == STAR == 1
  for raw, expected in ((None, 1), (0, 0), (1, 1), ("0", 0), (b"0", 0), ("1", 1), (b"1", 1), (2, 1), (-1, 1), ("x", 1),
                        (True, 1), (False, 1)):
    assert normalize_cluster_lane_change_effect(raw) == expected, raw


def test_the_setting_is_registered_and_in_carrot_web_external_hud_basic():
  keys = (ROOT / "common" / "params_keys.h").read_text()
  assert '{"ClusterHudLaneChangeEffect", {PERSISTENT, INT, "1"}},' in keys, "the shooting star by default"
  catalog = json.loads((ROOT / "selfdrive" / "carrot_settings.json").read_text())
  entry = next(p for p in catalog["params"] if p["name"] == CLUSTER_LANE_CHANGE_EFFECT_PARAM)
  assert (entry["min"], entry["max"], entry["default"]) == (0, 1, 1)
  assert entry["title"].endswith("(1)") and entry["etitle"].endswith("(1)") and entry["ctitle"].endswith("(1)")
  for key in ("descr", "edescr", "cdescr"):
    assert "\n0: " in entry[key] and "\n1: " in entry[key], key
  assert "별똥별" in entry["descr"] and "Shooting star" in entry["edescr"]
  sections = [s for c in catalog["menu"] for g in c["groups"] for s in g.get("groups", []) if s.get("id") == "HUD_BASIC"]
  params = sections[0]["params"]
  assert params.index(CLUSTER_LANE_CHANGE_EFFECT_PARAM) == params.index("ClusterHudDisplayMode") + 1


def test_live_source_reads_the_setting_once_a_second(monkeypatch):
  import cluster_live
  source = object.__new__(cluster_live.OpenpilotLiveSource)
  reads = []

  class FakeParams:
    values = {CLUSTER_LANE_CHANGE_EFFECT_PARAM: 0, CLUSTER_LANE_CHANGE_TRIGGER_PARAM: 2, CLUSTER_LANE_CHANGE_COLOR_PARAM: 1}

    def get_int(self, key):
      reads.append(key)
      value = self.values[key]
      if isinstance(value, Exception):
        raise value
      return value
  source.params = FakeParams()
  clock = [50.0]
  monkeypatch.setattr(cluster_live.time, "monotonic", lambda: clock[0])
  state = base_state()
  assert (state.lane_change_effect, state.lane_change_trigger, state.lane_change_color) == (1, 1, 0), \
    "the star, on openpilot's lane change, yellow"
  read = source._with_lane_change_effect(state)
  assert (read.lane_change_effect, read.lane_change_trigger, read.lane_change_color) == (0, 2, 1)
  source.params.values = {CLUSTER_LANE_CHANGE_EFFECT_PARAM: 1, CLUSTER_LANE_CHANGE_TRIGGER_PARAM: 1,
                          CLUSTER_LANE_CHANGE_COLOR_PARAM: 0}
  clock[0] += 0.5
  assert source._with_lane_change_effect(state).lane_change_effect == 0, "cached for a second"
  clock[0] += 0.6
  assert source._with_lane_change_effect(state) is state, "back to the defaults, the state is passed through"
  assert reads == [CLUSTER_LANE_CHANGE_EFFECT_PARAM, CLUSTER_LANE_CHANGE_TRIGGER_PARAM, CLUSTER_LANE_CHANGE_COLOR_PARAM] * 2
  source.params.values = {CLUSTER_LANE_CHANGE_EFFECT_PARAM: 0, CLUSTER_LANE_CHANGE_TRIGGER_PARAM: KeyError("unknown"),
                          CLUSTER_LANE_CHANGE_COLOR_PARAM: 2}
  clock[0] += 1.0
  read = source._with_lane_change_effect(state)
  assert (read.lane_change_effect, read.lane_change_trigger, read.lane_change_color) == (0, 1, 2), \
    "a params build without one key: that one's default, the others read"
  source.params.values = {CLUSTER_LANE_CHANGE_EFFECT_PARAM: 0, CLUSTER_LANE_CHANGE_TRIGGER_PARAM: 2,
                          CLUSTER_LANE_CHANGE_COLOR_PARAM: KeyError("unknown")}
  clock[0] += 1.0
  read = source._with_lane_change_effect(state)
  assert (read.lane_change_effect, read.lane_change_trigger, read.lane_change_color) == (0, 2, 0), \
    "a params build without the colour key: yellow"
  source.params = None
  source._lane_change_effect_cache = None
  read = source._with_lane_change_effect(replace(state, lane_change_effect=0, lane_change_trigger=2, lane_change_color=2))
  assert (read.lane_change_effect, read.lane_change_trigger, read.lane_change_color) == (1, 1, 0), \
    "no Params (a Mac run, or a params build without the keys): the defaults"


def test_the_trigger_setting_normalizes_to_signal_lane_change_or_both():
  assert (L3.LANE_TRIGGER_SIGNAL, L3.LANE_TRIGGER_LANE_CHANGE, L3.LANE_TRIGGER_BOTH) == (0, 1, 2)
  for raw, expected in ((None, 1), (0, 0), (1, 1), (2, 2), ("0", 0), (b"2", 2), (" 2 ", 2), (3, 1), (-1, 1), ("x", 1),
                        (True, 1), (False, 1)):
    assert normalize_cluster_lane_change_trigger(raw) == expected, raw


def test_the_trigger_setting_is_registered_right_under_the_effect():
  keys = (ROOT / "common" / "params_keys.h").read_text()
  assert '{"ClusterHudLaneChangeEffectTrigger", {PERSISTENT, INT, "1"}},' in keys, "openpilot's lane change by default"
  catalog = json.loads((ROOT / "selfdrive" / "carrot_settings.json").read_text())
  entry = next(p for p in catalog["params"] if p["name"] == CLUSTER_LANE_CHANGE_TRIGGER_PARAM)
  assert (entry["min"], entry["max"], entry["default"]) == (0, 2, 1)
  assert entry["title"].endswith("(1)") and entry["etitle"].endswith("(1)") and entry["ctitle"].endswith("(1)")
  for key in ("descr", "edescr", "cdescr"):
    assert all(f"\n{v}: " in entry[key] for v in (0, 1, 2)), key
  assert "깜빡이" in entry["descr"] and "초록" not in entry["descr"] and "green" not in entry["edescr"]
  assert "외부 HUD 차선변경 색" in entry["descr"], "trigger 2 points to the colour's setting"
  effect = next(p for p in catalog["params"] if p["name"] == CLUSTER_LANE_CHANGE_EFFECT_PARAM)
  assert entry["title"].removesuffix("(1)") in effect["descr"], "the look's setting points to the timing's"
  sections = [s for c in catalog["menu"] for g in c["groups"] for s in g.get("groups", []) if s.get("id") == "HUD_BASIC"]
  params = sections[0]["params"]
  assert params.index(CLUSTER_LANE_CHANGE_TRIGGER_PARAM) == params.index(CLUSTER_LANE_CHANGE_EFFECT_PARAM) + 1


@pytest.mark.parametrize("effect", [L3.LANE_EFFECT_AMBIENT, STAR])
def test_trigger_0_runs_the_effect_white_on_a_turn_signal(effect):
  for case in (SIGNAL, WAITING, LEFT):
    views = run(L3.Layout3Animator(seed=1), base_state(**case, lane_change_effect=effect, lane_change_trigger=0), 0.5, 10)
    assert all(v.lane_side == "left" and v.lane_color == WHITE for v in views), case
    assert views[-1].lane_phase > 0.0
  animator = L3.Layout3Animator(seed=1)
  run(animator, base_state(**SIGNAL, lane_change_trigger=0), 0.5, 10)
  gap = run(animator, base_state(lane_change_trigger=0), 0.5, 10, start=100.6)
  assert all(v.lane_side == "left" for v in gap), "a blink's dark half (up to 0.7 s) keeps it running"
  off = run(animator, base_state(lane_change_trigger=0), 0.5, 10, start=101.2)[-1]
  assert off.lane_side is None and off.sparks == ()


def test_trigger_2_is_white_on_a_signal_and_turns_its_colour_while_openpilot_changes_lanes():
  animator = L3.Layout3Animator(seed=1)
  signal = run(animator, base_state(**WAITING, lane_change_effect=STAR, lane_change_trigger=2), 0.5, 10)
  assert all(v.lane_side == "left" and v.lane_color == WHITE for v in signal), "its signal, not yet moving: white"
  phase = signal[-1].lane_phase
  moving = run(animator, base_state(**LEFT, lane_change_effect=STAR, lane_change_trigger=2), 0.5, 10, start=100.6)
  assert moving[0].lane_side == "left" and moving[0].lane_phase == pytest.approx(phase + 0.1 * L3.STAR_LOOP_RATE), \
    "the same star keeps flying, only its colour changes"
  assert moving[0].lane_color not in (WHITE, YELLOW), "it blends over a quarter second"
  assert moving[-1].lane_color == YELLOW
  after = run(animator, base_state(**SIGNAL, lane_change_effect=STAR, lane_change_trigger=2), 0.7, 10, start=101.2)
  assert after[-1].lane_side == "left" and after[-1].lane_color == WHITE, "the signal still on after it: white again"
  off = run(animator, base_state(lane_change_effect=STAR, lane_change_trigger=2), 1.0, 10, start=102.0)[-1]
  assert off.lane_side is None and off.sparks == ()
  fresh = run(L3.Layout3Animator(seed=1), base_state(**LEFT, lane_change_trigger=2), 0.0, 10)[0]
  assert fresh.lane_color == YELLOW, "a lane change seen first starts in its colour"


def test_the_colour_setting_normalizes_to_yellow_blue_or_orange():
  for raw, expected in ((None, 0), (0, 0), (1, 1), (2, 2), ("1", 1), (b"2", 2), (" 2 ", 2), (3, 0), (-1, 0), ("x", 0),
                        (True, 0), (False, 0)):
    assert normalize_cluster_lane_change_color(raw) == expected, raw
  assert L3.LANE_CHANGE_AUTO_COLORS == ((0xFA, 0xFF, 0x51, 255), (0x38, 0xBD, 0xF8, 255), (0xFA, 0xBB, 0x1A, 255)), \
    "the asked-for #FAFF51, #38BDF8, #FABB1A"


def test_the_colour_setting_is_registered_right_under_the_timing():
  keys = (ROOT / "common" / "params_keys.h").read_text()
  assert '{"ClusterHudLaneChangeColor", {PERSISTENT, INT, "0"}},' in keys, "yellow by default"
  catalog = json.loads((ROOT / "selfdrive" / "carrot_settings.json").read_text())
  entry = next(p for p in catalog["params"] if p["name"] == CLUSTER_LANE_CHANGE_COLOR_PARAM)
  assert (entry["min"], entry["max"], entry["default"]) == (0, 2, 0)
  assert entry["title"].endswith("(1)") and entry["etitle"].endswith("(1)") and entry["ctitle"].endswith("(1)")
  for key in ("descr", "edescr", "cdescr"):
    assert all(f"\n{v}: " in entry[key] for v in (0, 1, 2)), key
    assert all(code in entry[key] for code in ("#FAFF51", "#38BDF8", "#FABB1A")), key
  assert "노란색" in entry["descr"] and "파란색" in entry["descr"] and "주황색" in entry["descr"]
  trigger = next(p for p in catalog["params"] if p["name"] == CLUSTER_LANE_CHANGE_TRIGGER_PARAM)
  assert trigger["title"].removesuffix("(1)") in entry["descr"], "the colour's setting points to the timing's"
  sections = [s for c in catalog["menu"] for g in c["groups"] for s in g.get("groups", []) if s.get("id") == "HUD_BASIC"]
  params = sections[0]["params"]
  assert params.index(CLUSTER_LANE_CHANGE_COLOR_PARAM) == params.index(CLUSTER_LANE_CHANGE_TRIGGER_PARAM) + 1


@pytest.mark.parametrize("choice", [0, 1, 2])
def test_trigger_2_takes_the_chosen_colour_and_signals_stay_white(choice):
  colour = L3.LANE_CHANGE_AUTO_COLORS[choice]
  animator = L3.Layout3Animator(seed=1)
  signal = run(animator, base_state(**WAITING, lane_change_trigger=2, lane_change_color=choice), 0.5, 10)
  assert signal[-1].lane_color == WHITE
  moving = run(animator, base_state(**LEFT, lane_change_trigger=2, lane_change_color=choice), 0.5, 10, start=100.6)
  assert moving[-1].lane_color == colour
  for trigger in (0, 1):   # only trigger 2 colours openpilot's lane change
    view = run(L3.Layout3Animator(seed=1), base_state(**LEFT, lane_change_trigger=trigger, lane_change_color=choice),
               0.5, 10)[-1]
    assert view.lane_side == "left" and view.lane_color == WHITE, trigger


def test_an_unknown_colour_value_is_yellow():
  view = run(L3.Layout3Animator(seed=1), base_state(**LEFT, lane_change_trigger=2, lane_change_color=9), 0.5, 10)[-1]
  assert view.lane_color == YELLOW


def test_trigger_1_and_unknown_values_keep_the_lane_change_only():
  for trigger in (1, 7):
    animator = L3.Layout3Animator(seed=1)
    assert run(animator, base_state(**SIGNAL, lane_change_trigger=trigger), 0.5, 10)[-1].lane_side is None
    moving = run(animator, base_state(**LEFT, lane_change_trigger=trigger), 0.5, 10, start=101.0)[-1]
    assert moving.lane_side == "left" and moving.lane_color == WHITE, trigger


def test_star_travel_and_tail_follow_the_design():
  assert L3.star_travel(0.0) == 0.0
  assert L3.star_travel(1.0) == pytest.approx(1120.0)
  assert L3.star_travel(0.5) == pytest.approx(1120.0 * (1 - 0.5 ** 1.8))
  color = L3.LANE_CHANGE
  stops = L3.star_tail_stops(color, L3.STAR_TAIL)
  assert [f for f, _ in stops] == pytest.approx([0.0, 0.18, 0.6, 1.0])
  assert [c[3] for _, c in stops] == [round(0.96 * 255), round(0.88 * 255), round(0.25 * 255), 0]
  long = L3.star_tail_stops(color, 500.0)
  assert long[1][0] * 500.0 == pytest.approx(0.18 * L3.STAR_TAIL), "the white head keeps its 50 px"
  assert long[2][0] * 500.0 > 0.6 * L3.STAR_TAIL and long[-1][0] == 1.0, "the fade stretches"
  assert L3.star_tail_stops(color, 100.0) == stops, "never shorter than the design's tail"


def test_the_shooting_star_is_the_default_and_0_is_the_ambient_curtain():
  animator = L3.Layout3Animator(seed=1)
  star = run(animator, base_state(**LEFT), 0.5, 10)[-1]
  assert star.lane_effect == STAR and star.sparks, "nothing set: the shooting star"
  animator = L3.Layout3Animator(seed=1)
  views = run(animator, base_state(**LEFT, lane_change_effect=L3.LANE_EFFECT_AMBIENT), 0.5, 10)
  assert all(v.lane_effect == L3.LANE_EFFECT_AMBIENT and v.sparks == () and v.star_sweep == 0.0 for v in views)
  assert views[-1].lane_phase == pytest.approx(0.5 * L3.CURTAIN_LOOP_RATE)


def test_shooting_star_loops_at_its_own_rate_on_the_signalled_side():
  animator = L3.Layout3Animator(seed=1)
  views = run(animator, base_state(**RIGHT, lane_change_effect=STAR), 0.5, 10)
  last = views[-1]
  assert last.lane_effect == STAR and last.lane_side == "right"
  assert last.lane_phase == pytest.approx(0.5 * L3.STAR_LOOP_RATE)
  assert last.star_travel == pytest.approx(L3.star_travel(0.5 * L3.STAR_LOOP_RATE))
  assert last.sparks and all(MID <= x <= L3.DESIGN_W for x, *_ in last.sparks), "sparks stay on the right"
  assert all(x < MID + last.star_travel + 1.0 for x, *_ in last.sparks), "behind the head"


def test_at_10_fps_the_tail_covers_the_sweep_and_sparks_trail_instead_of_clumping():
  animator = L3.Layout3Animator(seed=3)
  views = run(animator, base_state(**LEFT, lane_change_effect=STAR), 0.3, 10)
  second = views[1]       # 0.1 s in: the head has jumped ~190 px from the centre
  assert second.star_sweep == pytest.approx(L3.star_travel(0.1 * L3.STAR_LOOP_RATE))
  assert second.star_sweep > 150.0
  xs = [x for x, *_ in second.sparks]
  assert len(xs) >= 2 and max(xs) - min(xs) > 80.0, "this frame's sparks are spread along the sweep"
  assert all(x <= MID for x in xs), "and stay on the left"


def test_sparks_come_at_the_same_rate_whatever_the_frame_rate():
  counts = {}
  for fps in (10, 30, 60):
    animator = L3.Layout3Animator(seed=7)
    views = run(animator, base_state(**LEFT, lane_change_effect=STAR), 2.0, fps)
    counts[fps] = sum(len(v.sparks) for v in views) / len(views)
  assert counts[10] == pytest.approx(counts[60], rel=0.35), counts
  assert counts[30] == pytest.approx(counts[60], rel=0.35), counts
  assert counts[60] < L3.SPARK_MAX


def test_a_new_loop_starts_from_the_centre():
  animator = L3.Layout3Animator(seed=1)
  views = run(animator, base_state(**LEFT, lane_change_effect=STAR), 1.2, 10)
  wrapped = [v for prev, v in zip(views, views[1:], strict=False) if v.lane_phase < prev.lane_phase]
  assert wrapped, "it loops"
  assert all(v.star_sweep == pytest.approx(v.star_travel) for v in wrapped), "the sweep starts at the centre"


def test_collision_side_change_and_effect_change_reset_the_star():
  animator = L3.Layout3Animator(seed=1)
  state = base_state(**LEFT, lane_change_effect=STAR)
  views = run(animator, state, 0.4, 10)
  assert views[-1].sparks
  collision = animator.update(replace(state, left_blindspot=True), 100.5)
  assert collision.collision and collision.sparks == (), "signalling into a blind spot: the red bar only"
  run(animator, state, 0.3, 10, start=100.6)
  flipped = animator.update(replace(state, **RIGHT, left_signal=False), 101.0)
  assert flipped.lane_side == "right" and flipped.lane_phase == pytest.approx(0.1 * L3.STAR_LOOP_RATE)
  assert all(x >= MID for x, *_ in flipped.sparks), "the left side's sparks went with it"
  ambient = animator.update(replace(state, lane_change_effect=0), 101.1)
  assert ambient.lane_effect == 0 and ambient.sparks == ()
  assert ambient.lane_phase == pytest.approx(0.1 * L3.CURTAIN_LOOP_RATE), "a switched effect starts its loop over"
  off = run(animator, replace(state, lane_change=None, lane_change_phase="idle", left_signal=False), 1.0, 10,
            start=101.2)[-1]
  assert off.lane_side is None and off.sparks == ()


@pytest.mark.parametrize("effect", [L3.LANE_EFFECT_AMBIENT, STAR])
def test_a_turn_signal_alone_shows_no_effect(effect):
  """Only openpilot's own lane change runs the effect: not a turn signal, nor one waiting for its lane change."""
  animator = L3.Layout3Animator(seed=1)
  for state in (base_state(left_signal=True, lane_change_effect=effect),
                base_state(left_signal=True, lane_change="left", lane_change_phase="preparing", lane_change_effect=effect)):
    views = run(animator, state, 1.0, 10)
    assert all(v.lane_side is None and v.lane_phase == 0.0 and v.sparks == () and v.star_sweep == 0.0
               for v in views), state.lane_change_phase
  started = run(animator, base_state(**LEFT, lane_change_effect=effect), 0.3, 10, start=101.0)[-1]
  assert started.lane_side == "left" and started.lane_phase > 0.0


def test_the_same_seed_gives_the_same_sparks():
  state = base_state(**LEFT, lane_change_effect=STAR)
  a = run(L3.Layout3Animator(seed=5), state, 0.6, 10)[-1].sparks
  b = run(L3.Layout3Animator(seed=5), state, 0.6, 10)[-1].sparks
  assert a and a == b


@pytest.fixture
def renderer_class():
  pytest.importorskip("pyray")
  try:
    from cluster_renderer import ClusterUiRenderer
  except Exception as exc:  # the renderer needs openpilot's transformations and native helpers
    pytest.skip(f"renderer import unavailable: {exc}")
  return ClusterUiRenderer


@pytest.mark.skipif(os.environ.get("CLUSTER_RENDER_TESTS") != "1", reason="needs a GL window; set CLUSTER_RENDER_TESTS=1")
def test_layout3_draws_the_shooting_star_in_its_half(renderer_class):
  """Real raylib frames at 10 FPS: the star's head, tail and sparks show on the lane change side's top edge only."""
  import io
  from PIL import Image
  renderer = renderer_class(display_mode=3)
  clock = [100.0]
  renderer._l3_now = lambda: clock[0]
  bg = L3.BG[:3]

  def frame(state):
    clock[0] += 0.1
    return Image.open(io.BytesIO(renderer.render_to_png_bytes(state))).convert("RGB")

  def lit(image, box, step=2, threshold=120):
    x0, y0, x1, y1 = box
    return sum(1 for y in range(y0, y1, step) for x in range(x0, x1, step)
               if sum(abs(a - b) for a, b in zip(image.getpixel((x, y)), bg, strict=True)) > threshold)
  try:
    renderer.open(hidden=True)
    state = base_state(**LEFT, lane_change_effect=STAR)
    frame(state)
    for _ in range(3):
      image = frame(state)
    assert renderer._ambient_step_errors_logged == set()
    head = int(MID - L3.star_travel(0.3 * L3.STAR_LOOP_RATE))
    assert min(image.getpixel((head, 2))) > 200, "the head is white"
    assert lit(image, (head, 0, int(MID), 6)) > 100, "the tail runs back towards the centre"
    # the right half, around the clock that straddles the centre (y 38-70, x up to ~1005)
    assert lit(image, (int(MID) + 4, 0, 1920, 30)) + lit(image, (1020, 0, 1920, 80)) == 0, "nothing on the right"
    assert lit(image, (head + 40, 8, 900, 60), step=1, threshold=60) > 3, "sparks under the tail"
    assert lit(image, (0, 0, head - 40, 50)) == 0, "nothing ahead of the head (above the lifted speed)"
    ambient = frame(replace(state, lane_change_effect=0))
    assert lit(ambient, (0, 0, 900, 70), step=4) > lit(image, (0, 0, 900, 70), step=4), "0 is the ambient curtain"
    for _ in range(5):   # past the lane change's hold
      signal_only = frame(replace(state, lane_change=None, lane_change_phase="idle"))
    assert lit(signal_only, (0, 0, 900, 40), step=2) == 0, "a turn signal alone draws no star"
    # ClusterHudLaneChangeEffectTrigger 2: the signal alone white, openpilot's lane change in ClusterHudLaneChangeColor's
    for _ in range(4):
      white = frame(replace(state, lane_change=None, lane_change_phase="idle", lane_change_trigger=2))

    def star_pixels(image):   # the lit pixels along the top edge of the left half
      return [p for p in (image.getpixel((x, 3)) for x in range(0, int(MID), 2)) if sum(p) > 200]
    white_px = star_pixels(white)
    assert white_px and all(abs(p[0] - p[1]) < 40 and abs(p[1] - p[2]) < 40 for p in white_px), "a signal alone: white"
    looks = {0: lambda p: abs(p[0] - p[1]) < 40 and p[2] < min(p[0], p[1]) - 60,      # yellow #FAFF51
             1: lambda p: p[2] > p[0] + 60,                                              # blue #38BDF8
             2: lambda p: p[0] > p[1] + 20 and p[1] > p[2] + 40}                         # orange #FABB1A
    for choice, look in looks.items():
      for _ in range(4):
        coloured = frame(replace(state, lane_change_trigger=2, lane_change_color=choice))
      px = star_pixels(coloured)
      assert px and sum(1 for p in px if look(p)) > len(px) // 3, choice
      if os.environ.get("CLUSTER_RENDER_OUT"):
        coloured.save(os.path.join(os.environ["CLUSTER_RENDER_OUT"], f"lane_colour_{choice}.png"))
    assert renderer._ambient_step_errors_logged == set()
  finally:
    renderer.close()
