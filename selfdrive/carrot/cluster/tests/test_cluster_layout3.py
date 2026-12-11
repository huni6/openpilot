"""HUD layout 3 (ClusterHudDisplayMode 3): the custom cluster v13.2 design, ported from WIP-FR without the alert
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
           "phone_media": None}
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
  assert L3.safety_sign(state) == L3.SafetySign(1, "limit", 445, 80, caption="과속단속")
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
  assert (section.style, section.limit, section.distance_m, section.caption) == ("limit", 100, 3240, "구간단속 중")
  assert L3.safety_sign(sign_state(0, 200, 60)).caption == "신호·과속"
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


def test_gauge_and_gap_pills():
  assert L3.gauge_fraction(100) == 0.5 and L3.gauge_fraction(260) == 1.0 and L3.gauge_fraction(None) == 0.0
  on = base_state(cruise_display_state="engaged", cruise_kph=100, cruise_gap=3)
  assert L3.gap_pills(on) == (True, True, True, False)
  assert L3.gap_pills(replace(on, cruise_display_state="off")) == (False, False, False, False)
  rects = L3.pill_rects()
  assert rects[0][0] == L3.LEFT_X and abs(rects[-1][0] + rects[-1][2] - (L3.LEFT_X + L3.LEFT_W)) < 1e-6


def test_layout_matches_the_design_rhythm():
  # left group: top 96, rows 140 / 10+54 / 18+6 / 6+16 / 14+13 (design px), centred on the stage's middle
  assert L3.SPEED_CY == 166.0 and L3.CRUISE_CY == 273.0 and L3.BAR_Y == 318.0 and L3.PILL_Y == 360.0
  assert L3.CONTENT_Y == 9.0, "the 462 px design sits in the middle of the 480 px panel"
  assert abs(L3.COVER_Y + L3.MUSIC_H * 0.5 - L3.DESIGN_H * 0.5) < 1e-6, "music block centred"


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


def test_animator_holds_the_signal_side_through_a_blink_gap():
  anim = L3.Layout3Animator()
  on = base_state(left_signal=True)
  off = base_state(left_signal=False)
  t = 0.0
  for _ in range(10):
    t += 0.05
    view = anim.update(on, t)
  assert view.lane_side == "left" and view.lane_phase > 0.3
  phase = view.lane_phase
  t += 0.4
  view = anim.update(off, t)
  assert view.lane_side == "left" and view.lane_phase > phase, "the curtain keeps running through the dark half"
  t += 1.0
  view = anim.update(off, t)
  assert view.lane_side is None and view.lane_phase == 0.0
  view = anim.update(base_state(left_signal=True, right_signal=True), t + 0.05)
  assert view.lane_side is None, "hazards run no curtain"
  view = anim.update(base_state(lane_change="right"), t + 0.1)
  assert view.lane_side == "right"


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
  assert view.collision and view.bsd_right == pytest.approx(L3.pulse_alpha(t))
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
  shown = L3.SafetySign(1, "limit", 120, 80, caption="과속단속")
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
  view = anim.update(sign_state(1, 300, 80, left_signal=True), 0.2)
  assert view.sign_alpha == 1.0
  assert anim.update(sign_state(1, 300, 80, left_signal=True), 0.3).lane_phase == pytest.approx(0.164)
  assert anim.update(sign_state(1, 300, 80, left_signal=True), 5.3).lane_phase == pytest.approx(0.164 + 0.82 * 0.25)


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
                     left_signal=True, right_blindspot=True)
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
    assert ink((180, 110, 370, 240)) > 300, "speed digits"
    red = sum(1 for y in range(110, 240, 2) for x in range(180, 370, 2)
              if (lambda p: p[0] > 200 and p[1] < 140 and p[2] < 150)(image.getpixel((x, y))))
    assert red > 300, "overspeed: the speed is red above the camera's limit"
    assert ink((500, 110, 625, 240)) > 300, "camera sign"
    assert ink((1470, 320, 1830, 395)) > 200, "music title and artist"
    assert image.getpixel((600, 2))[0] > 160, "the white curtain along the top of the left half"
    assert image.getpixel((1400, 2))[0] < 60, "no curtain on the right half"
    r, g, b = image.getpixel((1915, 240))
    assert r > 120 and b < 60, ("the orange blind-spot wash on the right", (r, g, b))
    r, g, b = image.getpixel((960, 476))
    assert g > r + 40, ("the green engage wash along the bottom", (r, g, b))
    # a comma event: nothing in the middle of the panel (the only change this branch makes to the design)
    quiet = replace(state, left_signal=False, right_blindspot=False)
    for _ in range(20):
      clock[0] += 0.05
      renderer.render_to_png_bytes(quiet)
    event = replace(quiet, event_text="핸들을 잡아주세요", event_detail="조향 보조가 곧 꺼집니다", event_level="critical")
    with_event = Image.open(io.BytesIO(renderer.render_to_png_bytes(event))).convert("RGB")
    without = Image.open(io.BytesIO(renderer.render_to_png_bytes(quiet))).convert("RGB")
    middle = (700, 110, 1300, 400)
    assert with_event.crop(middle).tobytes() == without.crop(middle).tobytes(), "no comma event in the middle"
    lit = sum(1 for y in range(110, 400, 4) for x in range(700, 1300, 4)
              if sum(abs(a - b) for a, b in zip(with_event.getpixel((x, y)), bg, strict=True)) > 60)
    assert lit == 0, ("the middle stays background", lit)
    assert renderer._ambient_step_errors_logged == set()

    def frame(kind, limit=None):
      sign = replace(state, safety_sign_type=kind, safety_sign_distance_m=300, safety_sign_limit_kph=limit,
                     left_signal=False, right_blindspot=False)
      for _ in range(8):
        clock[0] += 0.05
        renderer.render_to_png_bytes(sign)
      return Image.open(io.BytesIO(renderer.render_to_png_bytes(sign))).convert("RGB")

    def count(img, test, box=(486, 95, 640, 245)):
      return sum(1 for y in range(box[1], box[3], 2) for x in range(box[0], box[2], 2) if test(img.getpixel((x, y))))
    yellow = count(frame(22), lambda p: p[0] > 220 and p[1] > 160 and p[2] < 60)
    assert yellow > 400, ("a bump is a yellow warning triangle", yellow)
    blue = count(frame(24), lambda p: p[2] > 200 and p[0] < 80)
    assert blue > 150, ("a tunnel is a blue sign", blue)
    bus = frame(9)
    assert count(bus, lambda p: p[0] > 200 and p[1] < 60) > 150, "a bus lane camera has the red ring"
    assert count(bus, lambda p: sum(p) < 90, (520, 150, 605, 200)) > 40, "and a dark label inside"
    assert count(bus, lambda p: sum(p) > 300, (470, 315, 655, 345)) > 30, "the caption under the distance"
    assert renderer._ambient_step_errors_logged == set()
  finally:
    renderer.close()
