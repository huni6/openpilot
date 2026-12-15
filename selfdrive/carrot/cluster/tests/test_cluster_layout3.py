"""HUD layout 3 (ClusterHudDisplayMode 3): the custom cluster v14 design, ported from WIP-FR without the alert
banner (no comma event in the middle) and drawn in Asta Sans."""
import os
import sys
import types
from dataclasses import replace
from pathlib import Path

import pytest

BUNDLE = Path(__file__).resolve().parents[1]     # the cluster modules import each other by bare name, as they run
if str(BUNDLE) not in sys.path:
  sys.path.insert(0, str(BUNDLE))

import cluster_layout3 as L3
from cluster_config import CLUSTER_DISPLAY_MODE_CUSTOM, cluster_display_custom_layout, cluster_display_shows_events
from cluster_layout3 import safety_sign_ahead
from cluster_models import PhoneMediaInfo, SimulatorInput
from cluster_simulator import ClusterSimulator


def base_state(**changes):
  """A quiet frame: openpilot off, no signals, blind spots, camera or music unless the test sets them."""
  quiet = {"event_text": "", "event_detail": "", "event_level": "", "cruise_display_state": "off", "lfa_active": False, "left_signal": False,
           "right_signal": False, "left_blindspot": False, "right_blindspot": False, "lane_change": None,
           "safety_sign_type": None, "safety_sign_distance_m": None, "safety_sign_limit_kph": None,
           "phone_media": None, "lane_change_effect": L3.LANE_EFFECT_AMBIENT}   # these tests check the curtain
  quiet.update(changes)
  return replace(ClusterSimulator().update(SimulatorInput(), 0.05), **quiet)


def test_display_mode_3_is_layout_3_without_events():
  assert CLUSTER_DISPLAY_MODE_CUSTOM == 3
  assert cluster_display_custom_layout(3)
  assert not cluster_display_shows_events(3)


def sign_state(kind, distance=445, limit=None, **changes):
  return base_state(safety_sign_type=kind, safety_sign_distance_m=distance, safety_sign_limit_kph=limit, **changes)


def test_a_speed_camera_shows_its_limit():
  assert L3.safety_sign(base_state(speed_limit_kph=60)) is None, "a road limit alone draws no sign (as the design)"
  state = sign_state(1, 445, 80, speed_kph=87, display_speed_kph=87)
  assert L3.safety_sign(state) == L3.SafetySign(1, "limit", 445, 80), "the limit and the distance, no caption (design)"
  assert L3.overspeed(state)
  assert not L3.overspeed(replace(state, display_speed_kph=80.4, speed_kph=80.4))
  assert L3.safety_sign(replace(state, safety_sign_distance_m=0)) is None
  assert L3.safety_sign(state, is_metric=False).limit == 50
  # a camera kind without its limit: the camera alone, and nothing to be over
  bare = sign_state(7, 300, None, speed_kph=87, display_speed_kph=87)
  assert L3.safety_sign(bare) == L3.SafetySign(7, "enforce", 300, icon="camera", caption="이동식 단속")
  assert not L3.overspeed(bare)


def test_each_kind_gets_its_own_sign_like_the_navdy():
  section = L3.safety_sign(sign_state(4, 3240, 100))
  assert (section.style, section.limit, section.distance_m, section.caption) == ("limit", 100, 3240, "")
  assert L3.safety_sign(sign_state(0, 200, 60)).caption == "", "a camera's sign has no caption, as the design"
  bus = L3.safety_sign(sign_state(9, 210))
  assert (bus.style, bus.label, bus.icon, bus.caption, bus.limit) == ("enforce", "BUS", "camera", "버스전용차로", None)
  assert L3.safety_sign(sign_state(6, 150)).icon == "signal"
  bump = L3.safety_sign(sign_state(22, 85, 35))
  assert (bump.style, bump.icon, bump.caption, bump.limit) == ("caution", "bump", "과속방지턱", None), \
    "a bump's set speed is not a limit"
  assert L3.safety_sign(sign_state(20, 300)).style == "caution"
  assert L3.safety_sign(sign_state(24, 900)).style == "info"
  assert L3.safety_sign(sign_state(14, 120)).style == "info"
  for kind in (21, 55, 56, 58, 62, 999):
    assert L3.safety_sign(sign_state(kind, 300)) is None, kind
  assert not L3.overspeed(sign_state(9, 210, speed_kph=120, display_speed_kph=120))


def test_every_listed_sign_is_well_formed():
  assert not set(L3.LIMIT_SIGNS) & set(L3.SIGNS)
  for kind, (style, label, icon, caption) in L3.SIGNS.items():
    assert style in ("enforce", "info", "caution"), kind
    assert icon in ("", "camera", "signal", "signal_v", "bump", "!"), kind
    assert label or icon, ("a sign needs a label or a pictogram", kind)
    assert len(label) <= 4 and len(caption) <= 9, kind


def test_warning_triangle_geometry():
  pts = L3.triangle_points(562.0, 175.0)
  assert pts == ((562.0, 103.0), (638.0, 235.0), (486.0, 235.0))
  inner = L3.triangle_points(562.0, 175.0, 11.0)
  assert inner[0][1] > 103.0 and inner[1][0] < 638.0 and inner[1][1] == pytest.approx(224.0)
  assert L3.triangle_width_at(562.0, 175.0, 90.0, 0.0) == 0.0
  assert L3.triangle_width_at(562.0, 175.0, 235.0, 0.0) == pytest.approx(152.0)


def test_camera_distance_and_sign_text_follow_the_design():
  assert L3.distance_text(445) == ("445", "m")
  assert L3.distance_text(999) == ("999", "m")
  assert L3.distance_text(1234) == ("1.2", "km")
  assert L3.distance_text(2400) == ("2.4", "km")
  assert L3.distance_text(100, is_metric=False) == ("328", "ft")
  assert L3.distance_text(1609, is_metric=False) == ("1.0", "mi")
  assert L3.limit_font_size("100") == 50.0 and L3.limit_font_size("80") == 58.0


def test_safety_sign_ahead_reads_carrot_man():
  def man(limit, dist, kind):
    return types.SimpleNamespace(xSpdLimit=limit, xSpdDist=dist, xSpdType=kind)
  # xSpdLimit is the target (posted limit x AutoNaviSpeedSafetyFactor): the sign shows the posted limit
  assert safety_sign_ahead(man(84, 445, 1), 1.05) == (1, 445, 80)
  assert safety_sign_ahead(man(80, 445, 1)) == (1, 445, 80)
  assert safety_sign_ahead(man(30, 120, 22)) == (None, None, None), "a bump's set speed is not a limit"
  assert safety_sign_ahead(man(0, 0, -1)) == (None, None, None)
  assert safety_sign_ahead(man(80, 0, 1)) == (None, None, None), "no distance, no sign"
  assert safety_sign_ahead(man(100, 2400, 4)) == (4, 2400, 100), "section enforcement: the distance left"
  assert safety_sign_ahead(None) == (None, None, None)
  assert safety_sign_ahead(types.SimpleNamespace()) == (None, None, None), "a message without the fields"
  assert safety_sign_ahead(man(80, 445, 1), 7.0) == (1, 445, 80), "a nonsense factor is ignored"


def test_safety_sign_ahead_falls_back_to_the_car_navigation():
  """Hyundai/Kia: the head unit's camera reaches Carrot only as carState.speedLimit (with the camera flag, which runs
  carState.speedLimitDistance); carrot_serv slows for it when the navigation app has no camera, so the sign shows it."""
  def man(limit, dist, kind):
    return types.SimpleNamespace(xSpdLimit=limit, xSpdDist=dist, xSpdType=kind)

  def car(limit, dist, real=0.0, warning=None):
    return types.SimpleNamespace(speedLimit=limit, speedLimitDistance=dist, naviCameraDistance=real,
                                 naviCameraWarning=dist > 0.0 if warning is None else warning)
  none = (None, None, None)
  assert safety_sign_ahead(man(0, 0, -1), 1.05, car(60.0, 342.6, 512.4)) == (L3.CAR_NAVI_CAMERA, 512, 60), \
    "the head unit's real distance, not carrot's virtual one"
  assert safety_sign_ahead(man(0, 0, -1), 1.05, car(60.0, 342.6)) == (L3.CAR_NAVI_CAMERA, None, 60), \
    "no real distance yet: the sign alone (the virtual 360 m read as a real one)"
  assert safety_sign_ahead(None, 1.0, car(80.0, 12.0, 12.0)) == (L3.CAR_NAVI_CAMERA, 12, 80), "without carrotMan too"
  assert safety_sign_ahead(None, 1.0, car(80.0, 0.3, 0.3)) == (L3.CAR_NAVI_CAMERA, 1, 80), "never rounds to no distance"
  assert safety_sign_ahead(None, 1.0, car(80.0, 0.0, 230.0, True)) == (L3.CAR_NAVI_CAMERA, 230, 80), \
    "the accelerator resets carrot's virtual distance; the matched camera stays"
  assert safety_sign_ahead(None, 1.0, car(80.0, 0.0, 0.0, True)) == (L3.CAR_NAVI_CAMERA, None, 80), \
    "and so does an unmatched warning's sign"
  assert safety_sign_ahead(None, 1.0, car(30.0, 180.0, 0.0, False)) == none, \
    "no warning (a 30 on a controlled-access road), whatever carrot's virtual distance"
  assert safety_sign_ahead(man(84, 445, 1), 1.05, car(60.0, 300.0, 280.0)) == (1, 445, 80), "the navigation app's first"
  assert safety_sign_ahead(man(0, 0, -1), 1.0, car(60.0, 0.0)) == none, "a road limit without the camera flag"
  assert safety_sign_ahead(man(0, 0, -1), 1.0, car(255.0, 100.0, 100.0)) == none, "255: no limit"
  assert safety_sign_ahead(man(0, 0, -1), 1.0, car(float("nan"), 100.0, 100.0)) == none
  assert safety_sign_ahead(man(0, 0, -1), 1.0, car(60.0, 100.0, float("nan"))) == (L3.CAR_NAVI_CAMERA, None, 60)
  assert safety_sign_ahead(man(0, 0, -1), 1.0, types.SimpleNamespace()) == none, "a carState without the fields"
  assert safety_sign_ahead(man(0, 0, -1), 1.0, types.SimpleNamespace(speedLimit=60.0, speedLimitDistance=300.0)) == \
    (L3.CAR_NAVI_CAMERA, None, 60), "an older carState without naviCameraDistance"
  assert safety_sign_ahead(man(30, 120, 22), 1.0, car(50.0, 200.0, 180.0)) == (L3.CAR_NAVI_CAMERA, 180, 50), \
    "a bump is no camera, the car's camera still is"


def test_live_source_shows_the_car_navigation_camera():
  """The live source hands carState to the camera lookup, so the EV6's head-unit camera reaches the sign."""
  import cluster_live
  source = object.__new__(cluster_live.OpenpilotLiveSource)
  car = types.SimpleNamespace(speedLimit=60.0, speedLimitDistance=360.0, naviCameraDistance=280.0, naviCameraWarning=True)
  man = types.SimpleNamespace(xSpdLimit=0, xSpdDist=0, xSpdType=-1)
  source.sm = types.SimpleNamespace(alive={"carrotMan": True, "carState": True})
  data = {"carState": car, "carrotMan": man}
  source._service_data = data.get
  source._speed_safety_factor = lambda: 1.05
  state = source._with_safety_sign(base_state())
  assert (state.safety_sign_type, state.safety_sign_distance_m, state.safety_sign_limit_kph) == \
    (L3.CAR_NAVI_CAMERA, 280, 60)
  assert L3.safety_sign(state) == L3.SafetySign(L3.CAR_NAVI_CAMERA, "limit", 280, 60)
  car.speedLimitDistance = car.naviCameraDistance = 0.0
  car.naviCameraWarning = False
  cleared = source._with_safety_sign(state)
  assert cleared.safety_sign_type is None and L3.safety_sign(cleared) is None, "the flag off clears it"


def test_a_car_navigation_camera_shows_the_limit_and_its_distance():
  state = sign_state(L3.CAR_NAVI_CAMERA, 360, 60, speed_kph=72, display_speed_kph=72)
  assert L3.safety_sign(state) == L3.SafetySign(L3.CAR_NAVI_CAMERA, "limit", 360, 60), "no caption, as the design"
  assert L3.safety_sign(sign_state(L3.CAR_NAVI_CAMERA, None, 60)) == \
    L3.SafetySign(L3.CAR_NAVI_CAMERA, "limit", None, 60), "without a distance: the sign alone"
  assert L3.overspeed(state), "the speed turns red above it too"
  assert L3.safety_sign(sign_state(L3.CAR_NAVI_CAMERA, None, None)) is None, "no limit, no sign"
  mph = L3.safety_sign(sign_state(L3.CAR_NAVI_CAMERA, None, 97), is_metric=False)
  assert mph is not None and mph.limit == 60


def test_gauge_and_gap_pills():
  assert L3.gauge_fraction(100) == 0.5 and L3.gauge_fraction(260) == 1.0 and L3.gauge_fraction(None) == 0.0
  on = base_state(cruise_display_state="engaged", cruise_kph=100, cruise_gap=3)
  assert L3.gap_pills(on) == (True, True, True, False)
  assert L3.gap_pills(replace(on, cruise_display_state="off")) == (False, False, False, False)
  rects = L3.pill_rects()
  assert rects[0][0] == L3.LEFT_X and abs(rects[-1][0] + rects[-1][2] - (L3.LEFT_X + L3.LEFT_W)) < 1e-6


def test_layout_matches_the_design_rhythm():
  # v14 left group: top 40, rows 140 / 10+54 / 18+6 / 6+16 / 14+13 (design px); its row guides sit at 110 and 217
  assert L3.SPEED_CY == 110.0 and L3.CRUISE_CY == 217.0 and L3.BAR_Y == 262.0 and L3.PILL_Y == 304.0
  assert L3.CAPTION_CY == 265.0, "the camera caption on the speed bar's row"
  assert L3.CONTENT_Y == 9.0, "the 462 px design sits in the middle of the 480 px panel"
  assert L3.COVER == 180.0 and L3.COVER_Y == 53.0, "this branch: a smaller cover on the speed's top (the design: 214 at 22)"
  assert L3.COVER_Y + L3.MUSIC_H == pytest.approx(331.2), "the music block's bottom"
  assert L3.ENGAGE_H == 180.0 and L3.ENGAGE_RADII[1] == 172.0, "this branch's taller engaged wash (the design: 132/126)"
  assert L3.ENGAGE_RADII[1] == round(L3.ENGAGE_H * 126 / 132), "the radial height keeps the design's ratio"
  assert L3.ENGAGE_RADIAL[0][1][3] == 71 and L3.ENGAGE_LINEAR[0][1][3] == 48, "the design's colours, unchanged"


def test_v14_lifts_the_content_56_px():
  """v14 moved the content up out of the steering wheel's shadow: the left group and the sign from top 96 to 40."""
  assert L3.LEFT_TOP == 96.0 - 56.0
  assert L3.PILL_Y + L3.PILL_H == pytest.approx(317.0), "the left group's bottom (the design's ~317)"


def test_the_smaller_cover_lines_up_with_the_speed_and_the_text_barely_moves():
  """Asked for on this branch (2026-12-14): the cover 214 -> 180 px, its top on the speed digits' top. Against the
  design's v14 (214 px at top 22) the cover's centre is 14 px lower and the title and artist 3 px higher."""
  design_cover_cy, design_title_cy, design_artist_cy = 22.0 + 107.0, 22.0 + 214.0 + 14.0 + 23.0, 318.1
  assert L3.COVER_Y + L3.COVER * 0.5 - design_cover_cy == pytest.approx(14.0)
  assert L3.TITLE_CY - design_title_cy == pytest.approx(-3.0)
  assert L3.ARTIST_CY - design_artist_cy == pytest.approx(-3.0)
  assert L3.COVER < L3.MUSIC_W, "the title and artist keep their 360 px"


def test_clock_is_12_hour_kst_without_am_pm():
  assert L3.clock_text(0.0) == "9:00"           # 1970-01-01 09:00 KST
  assert L3.clock_text(3 * 3600 + 61) == "12:01"
  assert L3.clock_text(4 * 3600) == "1:00"


def test_ambient_curtain_grows_holds_and_fades():
  assert L3.ambient_span(0.0) == (0.0, 1.0)
  grow, _ = L3.ambient_span(0.29)
  assert 700.0 < grow < 960.0, "ease-out: most of the way at half the growth time"
  assert L3.ambient_span(0.6) == (960.0, 1.0)
  assert L3.ambient_span(0.86)[1] == pytest.approx(0.5)
  assert L3.ambient_span(0.999)[1] < 0.01
  assert L3.LANE_CHANGE == (255, 255, 255, 255), "the turn-signal curtain is white"


def test_marquee_rests_then_scrolls_one_text_width_plus_gap():
  assert L3.marquee(300.0, 360.0, 5.0) is None, "a line that fits stays centred"
  width = 500.0
  duration = max(6.5, (width + 64.0) / 56.0)
  assert L3.marquee(width, 360.0, 0.1 * duration) == 0.0
  assert L3.marquee(width, 360.0, 0.57 * duration) == pytest.approx(-(width + 64.0) * 0.5, rel=1e-3)
  assert L3.marquee(width, 360.0, duration * 1.0001) == 0.0, "loops"


def test_collision_pulse_range_and_period():
  values = [L3.pulse_alpha(t / 100.0) for t in range(130)]
  assert min(values) == pytest.approx(0.22, abs=1e-3) and max(values) == pytest.approx(1.0, abs=1e-3)
  assert L3.pulse_alpha(0.3) == pytest.approx(L3.pulse_alpha(1.6))


def lane_change_state(side, phase="changing", **changes):
  return base_state(lane_change=side, lane_change_phase=phase, **changes)


def test_the_curtain_runs_only_while_openpilot_changes_lanes():
  anim = L3.Layout3Animator()
  t = 0.0
  for _ in range(10):
    t += 0.05
    view = anim.update(base_state(left_signal=True), t)
  assert view.lane_side is None and view.lane_phase == 0.0, "a turn signal alone runs no curtain"
  assert view.signal_side == "left", "but it is still the signalled side, for a blind-spot collision"
  for _ in range(4):
    t += 0.05
    view = anim.update(lane_change_state("left", "preparing", left_signal=True), t)
  assert view.lane_side is None, "waiting for the lane change (preLaneChange) runs none either"
  for _ in range(10):
    t += 0.05
    view = anim.update(lane_change_state("left", left_signal=True), t)
  assert view.lane_side == "left" and view.lane_phase > 0.3, "openpilot's lane change under way runs it"
  phase = view.lane_phase
  t += 0.2
  view = anim.update(lane_change_state(None, "idle", left_signal=True), t)
  assert view.lane_side == "left" and view.lane_phase > phase, "a dropped frame does not cut it"
  t += 0.4
  view = anim.update(lane_change_state(None, "idle", left_signal=True), t)
  assert view.lane_side is None and view.lane_phase == 0.0, "it ends with the lane change, the signal still on"
  view = anim.update(lane_change_state("right", "recentering"), t + 0.05)
  assert view.lane_side is None, "the cluster's own recentering after it is not one"
  view = anim.update(lane_change_state("right"), t + 0.1)
  assert view.lane_side == "right"


def test_animator_holds_the_signal_side_through_a_blink_gap():
  anim = L3.Layout3Animator()
  on = base_state(left_signal=True)
  off = base_state(left_signal=False)
  t = 0.0
  for _ in range(10):
    t += 0.05
    view = anim.update(on, t)
  assert view.signal_side == "left"
  t += 0.4
  view = anim.update(off, t)
  assert view.signal_side == "left", "held through the dark half of the blink"
  t += 1.0
  view = anim.update(off, t)
  assert view.signal_side is None
  view = anim.update(base_state(left_signal=True, right_signal=True), t + 0.05)
  assert view.signal_side is None, "hazards signal no side"
  view = anim.update(base_state(lane_change="right"), t + 0.1)
  assert view.signal_side == "right"


def test_animator_fades_bsd_and_engage_and_pulses_a_collision():
  anim = L3.Layout3Animator()
  t = 0.0
  view = anim.update(base_state(right_blindspot=True), t)
  for _ in range(3):
    t += 0.05
    view = anim.update(base_state(right_blindspot=True), t)
  assert 0.5 < view.bsd_right < 1.0 and view.bsd_left == 0.0, "0.24 s fade in"
  for _ in range(3):
    t += 0.05
    view = anim.update(base_state(right_blindspot=True), t)
  assert view.bsd_right == 1.0 and not view.collision
  t += 0.05
  view = anim.update(base_state(right_blindspot=True, right_signal=True), t)
  assert view.collision and view.bsd_right == pytest.approx(L3.pulse_alpha(t)), "a turn signal is enough"
  assert view.signal_side == "right" and view.lane_side is None
  t += 0.05
  view = anim.update(base_state(right_blindspot=True, left_signal=True), t)
  assert not view.collision, "signalling away from the occupied side"
  engaged = base_state(cruise_display_state="engaged", cruise_kph=100)
  for _ in range(4):
    t += 0.05
    view = anim.update(engaged, t)
  assert 0.5 < view.engage < 1.0, "0.32 s fade in"
  for _ in range(4):
    t += 0.05
    view = anim.update(base_state(lfa_active=True), t)
  assert view.engage == 1.0, "lateral only still counts as engaged"


def test_animator_fades_the_sign_out_with_its_last_value():
  anim = L3.Layout3Animator()
  cam = sign_state(1, 120, 80)
  shown = L3.SafetySign(1, "limit", 120, 80)
  t = 0.0
  for _ in range(6):
    t += 0.05
    view = anim.update(cam, t)
  assert view.sign == shown and view.sign_alpha == 1.0
  t += 0.05
  view = anim.update(base_state(), t)
  assert view.sign == shown and 0.0 < view.sign_alpha < 1.0
  for _ in range(4):
    t += 0.05
    view = anim.update(base_state(), t)
  assert view.sign is None and view.sign_alpha == 0.0


def test_animations_keep_real_time_at_the_hud_frame_rate():
  """At the default 10 FPS (0.1 s frames) the fades and the curtain run at the design's speed; a stall is bounded."""
  anim = L3.Layout3Animator()
  anim.update(base_state(), 0.0)
  view = anim.update(sign_state(1, 300, 80), 0.1)
  assert view.sign_alpha == pytest.approx(0.5)
  changing = {"lane_change": "left", "lane_change_phase": "changing"}
  view = anim.update(sign_state(1, 300, 80, **changing), 0.2)
  assert view.sign_alpha == 1.0
  assert anim.update(sign_state(1, 300, 80, **changing), 0.3).lane_phase == pytest.approx(0.164)
  assert anim.update(sign_state(1, 300, 80, **changing), 5.3).lane_phase == pytest.approx(0.164 + 0.82 * 0.25)


def test_the_sign_fades_over_the_background_opaque():
  assert L3.over_bg(L3.WHITE, 1.0) == L3.WHITE
  assert L3.over_bg(L3.SIGN_RING, 0.0) == L3.BG
  half = L3.over_bg(L3.WHITE, 0.5)
  assert half[3] == 255 and half[:3] == tuple(round((b + 255) / 2) for b in L3.BG[:3])
  assert L3.over_bg(L3.TEXT_MUTED, 1.0)[3] == 255 and L3.over_bg(L3.TEXT_MUTED, 1.0)[0] < 255


def test_music_needs_a_title_or_artist():
  assert L3.music(base_state(phone_media=None)) is None
  assert L3.music(base_state(phone_media=PhoneMediaInfo(title=" ", artist=""))) is None
  assert L3.music(base_state(phone_media=PhoneMediaInfo(title="CRASH", artist="ALLDAY PROJECT"))) == \
    ("CRASH", "ALLDAY PROJECT")


def test_gradient_stops():
  stops = ((0.0, (0, 0, 0, 0)), (0.5, (100, 100, 100, 100)), (1.0, (200, 200, 200, 200)))
  assert L3.stop_color(stops, -1.0) == (0, 0, 0, 0)
  assert L3.stop_color(stops, 0.25) == (50, 50, 50, 50)
  assert L3.stop_color(stops, 0.75) == (150, 150, 150, 150)
  assert L3.stop_color(stops, 2.0) == (200, 200, 200, 200)


@pytest.fixture
def renderer_class():
  pytest.importorskip("pyray")
  try:
    from cluster_renderer import ClusterUiRenderer
  except Exception as exc:  # the renderer needs openpilot's transformations and native helpers
    pytest.skip(f"renderer import unavailable: {exc}")
  return ClusterUiRenderer


def test_layout3_font_files_are_asta_sans():
  from fontTools.ttLib import TTFont
  import cluster_layout3_draw as D3
  for name, full in D3.L3_FONT_FILES.values():
    path = D3.FONT_DIR / name
    assert path.is_file(), name
    font = TTFont(path)
    assert font["name"].getDebugName(1) == "Asta Sans", name
    cmap = font.getBestCmap()
    assert all(cp in cmap for cp in range(0x20, 0x7F)), name
    assert (0xAC00 in cmap and 0xD7A3 in cmap) == full, name     # the full cuts keep every Hangul syllable
    upm = font["head"].unitsPerEm
    hhea = font["hhea"]
    assert D3.L3_EM_TO_RAYLIB == pytest.approx((hhea.ascent - hhea.descent) / upm), name


def test_render_uses_layout3_for_display_mode_3(renderer_class):
  from cluster_config import CLUSTER_SCREEN_MODE_DEFAULT
  renderer = object.__new__(renderer_class)
  renderer.screen_mode = CLUSTER_SCREEN_MODE_DEFAULT
  renderer._ambient_render_error_logged = False
  calls = []
  renderer._turn_signal_lights = lambda state: (False, False)
  renderer._profile_start = lambda: 0.0
  renderer._profile_add = lambda *args: None
  renderer._draw_layout3 = lambda state: calls.append("layout3")
  renderer._clear_ambient_dashboard = lambda: calls.append("clear")
  renderer._draw_ambient_dashboard = lambda state: calls.append("ambient")
  renderer._render_world = lambda state, lights: calls.append("world")
  renderer._draw_hud = lambda state, lights: calls.append("hud")
  for mode, expected in ((1, ["clear", "ambient"]), (2, ["clear", "ambient"]), (3, ["layout3"]), (4, ["clear", "ambient"])):
    calls.clear()
    renderer.set_display_mode(mode)
    renderer.render(base_state())
    assert calls == expected, mode

  def broken(state):
    raise RuntimeError("boom")
  renderer._draw_layout3 = broken
  renderer._append_ambient_diag = lambda *args: calls.append("diag")
  calls.clear()
  renderer.set_display_mode(3)
  renderer.render(base_state())
  assert calls == ["diag", "clear", "ambient"], "a failing layout 3 falls back to the ambient screen"


@pytest.mark.skipif(os.environ.get("CLUSTER_RENDER_TESTS") != "1", reason="needs a GL window; set CLUSTER_RENDER_TESTS=1")
def test_layout3_draws_every_section(renderer_class):
  """Real raylib frames (Mac/Linux desktop): no section fails; speed, sign, music, curtain and washes show up."""
  import io
  from PIL import Image
  music = PhoneMediaInfo(title="밤하늘을 가로지르는 아주 긴 노래 제목입니다", artist="아이유 (IU)", is_playing=True)
  state = base_state(speed_kph=87, display_speed_kph=87, cruise_kph=100, cruise_display_state="engaged", lfa_active=True,
                     cruise_gap=3, safety_sign_type=1, safety_sign_distance_m=445, safety_sign_limit_kph=80,
                     phone_media=music,
                     lane_change="left", lane_change_phase="changing", left_signal=True, right_blindspot=True)
  renderer = renderer_class(display_mode=3)
  clock = [0.0]
  renderer._l3_now = lambda: clock[0]
  try:
    renderer.open(hidden=True)
    for _ in range(30):
      clock[0] += 0.05
      renderer.render_to_png_bytes(state)
    image = Image.open(io.BytesIO(renderer.render_to_png_bytes(state))).convert("RGB")
    assert renderer._ambient_step_errors_logged == set()
    bg = L3.BG[:3]

    def ink(box):
      x0, y0, x1, y1 = box
      return sum(1 for y in range(y0, y1, 2) for x in range(x0, x1, 2)
                 if sum(abs(a - b) for a, b in zip(image.getpixel((x, y)), bg, strict=True)) > 120)
    assert ink((180, 54, 370, 184)) > 300, "speed digits"
    red = sum(1 for y in range(84, 184, 2) for x in range(180, 370, 2)
              if (lambda p: p[0] > 200 and p[1] < 140 and p[2] < 150)(image.getpixel((x, y))))
    assert red > 300, "overspeed: the speed is red above the camera's limit"
    assert ink((500, 84, 625, 184)) > 300, "camera sign"
    assert ink((1470, 264, 1830, 340)) > 200, "music title and artist"
    text = sum(1 for y in range(345, 400, 2) for x in range(1470, 1830, 2) if min(image.getpixel((x, y))) > 120)
    assert text == 0, "no music text below its block (only the green wash)"
    assert image.getpixel((600, 2))[0] > 160, "the white curtain along the top of the left half"
    assert image.getpixel((1400, 2))[0] < 60, "no curtain on the right half"
    r, g, b = image.getpixel((1915, 240))
    assert r > 120 and b < 60, ("the orange blind-spot wash on the right", (r, g, b))
    r, g, b = image.getpixel((960, 476))
    assert g > r + 40, ("the green engage wash along the bottom", (r, g, b))
    # a comma event: nothing in the middle of the panel (the only change this branch makes to the design)
    quiet = replace(state, lane_change=None, lane_change_phase="idle", left_signal=False, right_blindspot=False)
    for _ in range(20):
      clock[0] += 0.05
      renderer.render_to_png_bytes(quiet)
    event = replace(quiet, event_text="핸들을 잡아주세요", event_detail="조향 보조가 곧 꺼집니다", event_level="critical")
    with_event = Image.open(io.BytesIO(renderer.render_to_png_bytes(event))).convert("RGB")
    without = Image.open(io.BytesIO(renderer.render_to_png_bytes(quiet))).convert("RGB")
    middle = (700, 110, 1300, 340)
    assert with_event.crop(middle).tobytes() == without.crop(middle).tobytes(), "no comma event in the middle"

    def lit_up(p):   # off the background, and not the 180 px engaged wash's green
      return sum(abs(a - b) for a, b in zip(p, bg, strict=True)) > 60 and not p[1] > 1.3 * max(p[0], p[2])
    lit = sum(1 for y in range(110, 340, 4) for x in range(700, 1300, 4) if lit_up(with_event.getpixel((x, y))))
    assert lit == 0, ("the middle stays background", lit)
    def greenish(p):
      return p[1] > 1.3 * max(p[0], p[2]) and p[1] > 40
    # 180 px (2026-12-15): visibly green from about y 354 (200 px: 340, the music's bottom)
    assert greenish(without.getpixel((960, 360))), ("the engaged wash shows 120 px up", without.getpixel((960, 360)))
    assert not greenish(without.getpixel((960, 340))), ("and fades out under the music's bottom", without.getpixel((960, 340)))

    def first_row(x0, x1, lit):
      return next(y for y in range(20, 240) if any(lit(without.getpixel((x, y))) for x in range(x0, x1)))
    speed_top = first_row(150, 390, lambda p: max(p) > 150)
    cover_top = first_row(1470, 1830, lambda p: sum(abs(a - b) for a, b in zip(p, bg, strict=True)) > 60)
    assert abs(speed_top - cover_top) <= 1, ("the cover's top on the speed digits' top", speed_top, cover_top)
    assert renderer._ambient_step_errors_logged == set()

    def frame(kind, limit=None, distance=300):
      sign = replace(state, safety_sign_type=kind, safety_sign_distance_m=distance, safety_sign_limit_kph=limit,
                     lane_change=None, lane_change_phase="idle", left_signal=False, right_blindspot=False)
      for _ in range(8):
        clock[0] += 0.05
        renderer.render_to_png_bytes(sign)
      return Image.open(io.BytesIO(renderer.render_to_png_bytes(sign))).convert("RGB")

    def count(img, test, box=(486, 39, 640, 189)):
      return sum(1 for y in range(box[1], box[3], 2) for x in range(box[0], box[2], 2) if test(img.getpixel((x, y))))
    yellow = count(frame(22), lambda p: p[0] > 220 and p[1] > 160 and p[2] < 60)
    assert yellow > 400, ("a bump is a yellow warning triangle", yellow)
    blue = count(frame(24), lambda p: p[2] > 200 and p[0] < 80)
    assert blue > 150, ("a tunnel is a blue sign", blue)
    bus = frame(9)
    assert count(bus, lambda p: p[0] > 200 and p[1] < 60) > 150, "a bus lane camera has the red ring"
    assert count(bus, lambda p: sum(p) < 90, (520, 94, 605, 144)) > 40, "and a dark label inside"
    assert count(bus, lambda p: sum(p) > 300, (470, 259, 655, 289)) > 30, "the caption under the distance"
    cam = frame(1, 80, 445)
    assert count(cam, lambda p: sum(p) > 300, (470, 205, 655, 240)) > 30, "a speed camera: the distance under the sign"
    assert count(cam, lambda p: sum(p) > 300, (470, 259, 655, 289)) == 0, "and no caption under it (as the design)"
    car = frame(L3.CAR_NAVI_CAMERA, 60, 360)
    assert count(car, lambda p: p[0] > 200 and p[1] < 60) > 150, "the car navigation's camera: the red ring"
    assert count(car, lambda p: sum(p) > 300, (470, 205, 655, 240)) > 30, "carrot's distance under it"
    assert count(car, lambda p: sum(p) > 300, (470, 259, 655, 289)) == 0, "and no caption"
    assert renderer._ambient_step_errors_logged == set()
  finally:
    renderer.close()
