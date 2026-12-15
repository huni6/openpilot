"""The stock navigation's camera distance for display (navi_camera.py): decoding, matching to the warning, retiring."""
import importlib
import itertools
import os
import sys
import types

import pytest

from opendbc.car.hyundai.navi_camera import (CAMERA_MATCH_MARGIN, CITY_WARNING_LEAD, HIGHWAY_WARNING_LEAD,
                                             NaviCameraDistance, camera_profile, camera_warning, controlled_access,
                                             navi_frames, raw_from_bytes, register_navi_messages, route_segment,
                                             warning_lead)

ALERT_SPOT = 16
_clock = itertools.count(1_000_000_000, 10_000_000)


def profile(value, offset, path_index=0, profile_type=ALERT_SPOT):
  return value | (offset << 32) | (path_index << 48) | (profile_type << 54)


def camera(limit, offset, kind=1, path_index=0):
  return profile(((limit // 5 + 1) << 4) | kind, offset, path_index)


def segment(path_index, route):
  return (path_index << 13) | (route << 22) | (6 << 24)


def stamped(*raws):
  """Frames as navi_frames gives them: (timestamp ns, raw), oldest first."""
  return [(next(_clock), raw) for raw in raws]


def test_decodes_carrot_wips_logged_camera_values():
  """carrot-wip's logged values: the low nibble is the kind, the rest (limit / 5) + 1."""
  for value, limit in ((0xB1, 50), (0x71, 30), (0xD1, 60), (0x150, 100)):
    cam = camera_profile(profile(value, 512))
    assert cam is not None and (cam.limit_kph, cam.offset_m) == (limit, 512)
  assert camera_profile(camera(60, 512, kind=0)).kind == 0 and camera_profile(camera(60, 512, kind=2)).kind == 2


def test_ignores_what_is_not_a_camera_ahead():
  assert camera_profile(camera(60, 512) & ~(0x1F << 54) | (15 << 54)) is None, "another profile type"
  assert camera_profile(camera(60, 512, kind=3)) is None, "kind 3: a mobile zone, not a fixed camera"
  assert camera_profile(profile(6, 120)) is None, "a speed bump"
  assert camera_profile(profile(0x77, 0)) is None, "kind 7, a limit zone with no distance"
  assert camera_profile(camera(60, 0)) is None and camera_profile(camera(60, 8191)) is None, "no distance"
  assert camera_profile(camera(60, 2501)) is None, "past 2.5 km"
  assert camera_profile(profile(0xFFFFFFFF, 512)) is None, "invalid value"
  assert camera_profile(profile(0x01, 512)) is None, "speed code 0"


def test_raw_payload_from_the_byte_signals():
  frames = [bytes.fromhex("d100000000021004"), bytes.fromhex("b10000004c011004")]
  values = {f"BYTE_{i + 1}": [f[i] for f in frames] for i in range(8)}
  assert [raw_from_bytes(values, k) for k in range(2)] == [int.from_bytes(f, "little") for f in frames]
  assert raw_from_bytes({}, 0) is None and raw_from_bytes(values, 5) is None


def test_route_segment():
  assert route_segment(segment(8, 1)) == (8, 1)
  assert route_segment(0xFFFFFFFFFFFFFFFF) is None, "the all-FF padding after a sparse update"


def test_which_warnings_count():
  assert camera_warning(True, 60.0, False) and not camera_warning(False, 60.0, False)
  assert not camera_warning(True, 0.0, False) and not camera_warning(True, 255.0, False)
  assert not camera_warning(True, 30.0, True), "a 30 on a controlled-access road is none (carrot-wip)"
  assert camera_warning(True, 30.0, False) and camera_warning(True, 100.0, True)
  assert controlled_access(1) and controlled_access(3.0) and not controlled_access(4) and not controlled_access(None)


def test_the_warning_takes_the_camera_of_its_limit_and_counts_it_down():
  nav = NaviCameraDistance()
  assert nav.update(1000.0, True, 60.0) == 0.0, "a warning with no profile yet: no distance"
  assert nav.update(1000.0, True, 60.0, stamped(camera(60, 330))) == 330.0
  assert nav.update(1100.0, True, 60.0) == 230.0, "the odometer counts it down"
  assert nav.update(1150.0, True, 60.0, stamped(camera(60, 175))) == 175.0, "a repeat refreshes it"
  assert nav.update(1324.6, True, 60.0) == 1.0, "under a metre: still a number"
  assert nav.update(1340.0, True, 60.0) == 0.0, "past it while the warning lasts (a section): no number, not 1 m"
  assert nav.update(1340.0, True, 60.0, stamped(camera(60, 1900))) == 0.0, "nor the section end's camera, 1.9 km on"
  assert nav.update(1345.0, False, 0.0) == 0.0
  assert nav.update(1346.0, True, 60.0) == 0.0, "the warning's end retired it"


def test_a_camera_seen_before_the_warning_is_used():
  nav = NaviCameraDistance()
  assert nav.update(0.0, False, 0.0, stamped(camera(80, 900))) == 0.0, "no warning: nothing to show"
  assert nav.update(500.0, True, 80.0) == 400.0


def test_a_camera_beyond_the_warnings_window_is_not_borrowed():
  """Only up to the warning lead from where the warning started plus the margin: not a section's end 2 km on."""
  nav = NaviCameraDistance()
  end = CITY_WARNING_LEAD + CAMERA_MATCH_MARGIN
  assert nav.update(0.0, True, 60.0, stamped(camera(60, int(end) + 20))) == 0.0
  assert nav.update(0.0, True, 60.0, stamped(camera(60, int(end) - 10))) == end - 10
  nav = NaviCameraDistance()
  assert nav.update(0.0, True, 100.0, stamped(camera(100, 1994)), on_controlled_access=True) == 0.0, \
    "a highway camera 2 km on (a section's end in carrot-wip's log)"


def test_the_warning_lead():
  assert warning_lead(50, False) == CITY_WARNING_LEAD == 600.0
  assert warning_lead(100, False) == warning_lead(60, True) == HIGHWAY_WARNING_LEAD == 1500.0, \
    "80 km/h and up, or a controlled-access road"
  assert warning_lead(255, True) == 255 * 6, "never under carrot's virtual distance"


def test_logged_ev6_highway_warning_1092_m_ahead():
  """261214_2122 (EV6, LinkClass 1): 0x150 at 1994 m (path 8) 32.8 s before the 100 km/h warning; the camera was then
  1092 m ahead, past carrot-wip's 640 m window, so the HUD showed no distance."""
  nav = NaviCameraDistance()
  nav.update(0.0, False, 100.0, stamped(camera(100, 1994, kind=0, path_index=8)), on_controlled_access=True)
  nav.update(902.0, False, 100.0, segments=stamped(segment(8, 0)), on_controlled_access=True)
  assert nav.update(902.0, True, 100.0, on_controlled_access=True) == 1092.0
  assert nav.update(1302.0, True, 100.0, on_controlled_access=True) == 692.0


def test_logged_ev6_city_warning_338_m_ahead():
  """261214_2132 (EV6, LinkClass 0): the 50 km/h warning started with the camera 338 m ahead (300 m plus the long
  offset); carrot-wip's 340 m window took it by 2 m, now with room to spare."""
  nav = NaviCameraDistance()
  nav.update(0.0, False, 50.0, stamped(camera(50, 900)))
  assert nav.update(562.0, True, 50.0) == 338.0
  nav = NaviCameraDistance()
  nav.update(0.0, False, 50.0, stamped(camera(50, 900)))
  assert nav.update(500.0, True, 50.0) == 400.0, "a head unit set to warn earlier still matches"


def test_after_passing_a_camera_the_warning_can_take_the_next_one():
  nav = NaviCameraDistance()
  assert nav.update(0.0, True, 60.0, stamped(camera(60, 300), camera(60, 800))) == 300.0
  assert nav.update(299.5, True, 60.0) == 1.0
  assert nav.update(305.0, True, 60.0) == 495.0, "passed with the warning still on: the next camera, 495 m on"
  assert nav.update(810.0, True, 60.0) == 0.0, "and past that one, none"


def test_a_nearer_camera_that_comes_later_takes_over():
  """The wide window can take a far camera first; the warned one's profile arriving a step later wins."""
  nav = NaviCameraDistance()
  assert nav.update(0.0, True, 60.0, stamped(camera(60, 600))) == 600.0
  assert nav.update(1.0, True, 60.0, stamped(camera(60, 298))) == 298.0
  assert nav.update(298.0, True, 60.0) == 1.0


def test_the_route_settling_on_another_path_moves_the_match():
  nav = NaviCameraDistance()
  assert nav.update(0.0, True, 60.0, stamped(camera(60, 600, path_index=5))) == 600.0
  assert nav.update(1.0, True, 60.0, stamped(camera(60, 300, path_index=7)), stamped(segment(7, 0))) == 300.0
  assert nav.matched.path_index == 7


def test_a_shown_camera_the_route_left_stays_until_something_replaces_it():
  nav = NaviCameraDistance()
  assert nav.update(0.0, True, 60.0, stamped(camera(60, 300, path_index=5))) == 300.0
  assert nav.update(10.0, True, 60.0, segments=stamped(segment(7, 0))) == 290.0


def test_a_warning_ending_just_after_its_camera_keeps_the_next_one():
  """0x4A3 runs ~5 Hz against CarState's 100 Hz: the warning can outlast its camera by a step."""
  nav = NaviCameraDistance()
  assert nav.update(0.0, True, 60.0, stamped(camera(60, 300), camera(60, 800))) == 300.0
  assert nav.update(300.0, True, 60.0) == 500.0, "passed with the warning on: the next one"
  assert nav.update(300.2, False, 60.0) == 0.0
  assert nav.update(500.0, True, 60.0) == 300.0, "its own warning still finds it"


def test_a_copy_of_a_passed_camera_sent_after_it_is_not_the_next_one():
  """Codex 2026-12-16: a copy at 321 m (20 m from 301 m) sent just after passing the 300 m camera."""
  nav = NaviCameraDistance()
  assert nav.update(0.0, True, 60.0, stamped(camera(60, 300), camera(60, 800))) == 300.0
  assert nav.update(300.0, True, 60.0) == 500.0
  assert nav.update(301.0, True, 60.0, stamped(camera(60, 20))) == 499.0
  assert nav.update(321.0, True, 60.0) == 479.0


@pytest.mark.parametrize("copy", [camera(60, 320, kind=2), camera(60, 305, path_index=8), camera(60, 345)],
                         ids=["other kind 20 m on", "other path 5 m on", "drifted repeat 45 m on"])
def test_a_copy_of_a_passed_camera_is_not_the_next_one(copy):
  nav = NaviCameraDistance()
  assert nav.update(0.0, True, 60.0, stamped(camera(60, 300), copy)) == 300.0
  assert nav.update(300.0, True, 60.0) == 0.0
  assert nav.update(330.0, True, 60.0) == 0.0


def test_another_limit_is_not_this_warning():
  nav = NaviCameraDistance()
  assert nav.update(0.0, True, 50.0, stamped(camera(60, 200))) == 0.0
  assert nav.update(10.0, True, 60.0) == 190.0, "a new limit starts a new warning"
  assert nav.update(20.0, True, 50.0) == 0.0, "and the 60 is retired with the old one"


def test_recalculating_drops_the_road_ahead_but_not_the_camera_being_shown():
  nav = NaviCameraDistance()
  assert nav.update(0.0, True, 60.0, stamped(camera(60, 300), camera(100, 1500))) == 300.0
  nav.update(10.0, True, 60.0, segments=stamped(segment(8, 2)))
  assert [cam.limit_kph for cam in nav.cameras] == [60]
  assert nav.update(20.0, True, 60.0) == 280.0


def test_a_profile_sent_before_the_recalculation_in_the_same_step_is_dropped():
  """Codex review 2026-12-14: one step's 0x4BE (old route) then 0x4B9 recalculating must not bring the old camera
  back; carrot-wip drops profiles at or before the recalculation's time."""
  nav = NaviCameraDistance()
  old, recalc, new = stamped(camera(60, 330), segment(8, 2), camera(60, 250))
  assert nav.update(0.0, True, 60.0, [old], [recalc]) == 0.0
  assert nav.cameras == []
  assert nav.update(0.0, True, 60.0, [new]) == 250.0, "one sent after it counts"


def test_a_new_route_path_drops_the_old_paths_cameras():
  """Codex review 2026-12-14: the route moves from path 5 to 7 with no recalculation in between."""
  nav = NaviCameraDistance()
  nav.update(0.0, False, 0.0, segments=stamped(segment(5, 1)))
  nav.update(0.0, False, 0.0, stamped(camera(60, 120, path_index=5), camera(80, 600, path_index=0)))
  nav.update(0.0, False, 0.0, segments=stamped(segment(7, 1)))
  assert [(cam.limit_kph, cam.path_index) for cam in nav.cameras] == [(80, 0)], "the main path's stay"
  assert nav.update(0.0, True, 60.0, stamped(camera(60, 330, path_index=7))) == 330.0


def test_the_first_path_after_a_recalculation_drops_the_others():
  """Codex review 2 (2026-12-14): recalculating, a path 5 camera arrives while no path is known, then path 7 is set."""
  nav = NaviCameraDistance()
  nav.update(0.0, False, 0.0, segments=stamped(segment(5, 2)))
  nav.update(0.0, False, 0.0, stamped(camera(60, 120, path_index=5)))
  nav.update(0.0, False, 0.0, segments=stamped(segment(7, 1)))
  assert nav.cameras == []
  assert nav.update(0.0, True, 60.0, stamped(camera(60, 330, path_index=7))) == 330.0


def test_a_camera_on_another_path_is_not_merged_into_one_nearby():
  """Codex review 2 (2026-12-14): path 0's 330 m and path 5's 335 m stay two, so moving off path 5 keeps path 0's."""
  for order in ((0, 5), (5, 0)):
    nav = NaviCameraDistance()
    nav.update(0.0, False, 0.0, stamped(*(camera(60, 330 if path == 0 else 335, path_index=path) for path in order)))
    assert len(nav.cameras) == 2
    nav.update(0.0, False, 0.0, segments=stamped(segment(7, 1)))
    assert nav.update(0.0, True, 60.0) == 330.0, order


def test_profiles_off_the_route_are_ignored():
  nav = NaviCameraDistance()
  assert nav.update(0.0, True, 60.0, stamped(camera(60, 300, path_index=63))) == 0.0, "path 63: none"
  nav.update(0.0, True, 60.0, segments=stamped(segment(5, 1)))
  assert nav.update(0.0, True, 60.0, stamped(camera(60, 250, path_index=7))) == 0.0, "a branch off the route"
  assert nav.update(0.0, True, 60.0, stamped(camera(60, 260, path_index=5))) == 260.0, "the route"
  nav = NaviCameraDistance()
  nav.update(0.0, False, 0.0, segments=stamped(segment(5, 1)))
  assert nav.update(0.0, True, 60.0, stamped(camera(60, 270, path_index=0))) == 270.0, "path 0, the main path"


def test_no_30_cameras_on_a_controlled_access_road():
  """Codex review 2026-12-14, carrot-wip's filter: a 30 km/h camera on a freeway, IC or JC is not one."""
  nav = NaviCameraDistance()
  nav.update(0.0, False, 0.0, stamped(camera(30, 160), camera(100, 400)), on_controlled_access=True)
  assert [cam.limit_kph for cam in nav.cameras] == [100]
  nav = NaviCameraDistance()
  nav.update(0.0, False, 0.0, stamped(camera(30, 160)))
  nav.update(0.0, False, 0.0, on_controlled_access=True)
  assert nav.cameras == [], "one held from before is dropped too"


def test_old_cameras_are_forgotten_and_the_list_stays_short():
  nav = NaviCameraDistance()
  nav.update(0.0, False, 0.0, stamped(camera(60, 100)))
  nav.update(131.0, False, 0.0)
  assert nav.cameras == [], "30 m behind"
  nav.update(0.0, False, 0.0, stamped(*(camera(30 + 5 * (i % 10), 40 + 60 * i) for i in range(40))))
  assert len(nav.cameras) == 32 and nav.cameras[0].target == 40.0


@pytest.fixture
def canfd_parser(tmp_path, monkeypatch):
  """opendbc's CANParser on a copy of the CAN-FD DBC (the hyundai_canfd name pulls in the checksum code)."""
  try:
    import openpilot.common.params  # noqa: F401  (opendbc.can's checksums import it; a Mac has no native Params)
  except Exception:
    for name in ("openpilot", "openpilot.common"):
      try:
        importlib.import_module(name)
      except Exception:
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    params = types.ModuleType("openpilot.common.params")
    params.Params = object
    monkeypatch.setitem(sys.modules, "openpilot.common.params", params)
  pytest.importorskip("cereal")
  from opendbc.can import CANParser
  from opendbc import DBC_PATH
  dbc = tmp_path / "navi_camera_test.dbc"
  dbc.write_bytes(open(os.path.join(DBC_PATH, "generator", "hyundai", "hyundai_canfd.dbc"), "rb").read())
  return lambda msgs: CANParser(str(dbc), msgs, 1)


def test_the_can_parser_hands_every_frame_of_a_step_with_its_time(canfd_parser):
  parser = canfd_parser([])
  register_navi_messages(parser)
  first, second = camera(60, 330), camera(100, 1400)
  parser.update([(1_000_000_000, [(0x4BE, first.to_bytes(8, "little"), 1)]),
                 (1_005_000_000, [(0x4BE, second.to_bytes(8, "little"), 1),
                                  (0x4B9, segment(8, 1).to_bytes(8, "little"), 1)])])
  assert navi_frames(parser, "NEW_MSG_4BE") == [(1_000_000_000, first), (1_005_000_000, second)]
  assert navi_frames(parser, "NEW_MSG_4B9") == [(1_005_000_000, segment(8, 1))]
  parser.update([(1_010_000_000, [])])
  assert navi_frames(parser, "NEW_MSG_4BE") == [], "a step without frames"
  assert parser.can_valid, "optional: never a fault"
  register_navi_messages(parser)   # twice: no duplicate registration


def test_a_fast_navi_message_does_not_tighten_the_bus_timeout(canfd_parser):
  """Codex review 2026-12-14: left to learn its rate, a 100 Hz 0x4B9 cut the bus timeout from the 50 Hz buttons'
  200 ms to 100 ms, so a 120 ms gap raised canTimeout. The pinned 1 Hz keeps the bus as it was."""
  def run(pin):
    parser = canfd_parser([("CRUISE_BUTTONS", 50)])
    if pin:
      register_navi_messages(parser)
    else:
      parser._add_message("NEW_MSG_4B9", float("nan"))
    t = 1_000_000_000
    for step in range(150):
      frames = [(0x4B9, segment(8, 1).to_bytes(8, "little"), 1)]
      if step % 2 == 0:
        frames.append((0x1CF, bytes(8), 1))
      parser.update([(t, frames)])
      t += 10_000_000
    parser.update([(t + 110_000_000, [])])
    return parser.bus_timeout
  assert run(pin=False), "the unpinned rate shows the problem"
  assert not run(pin=True)
