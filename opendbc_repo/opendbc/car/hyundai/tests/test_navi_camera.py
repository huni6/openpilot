"""The stock navigation's camera distance for display (navi_camera.py): decoding, matching to the warning, retiring."""
import importlib
import os
import sys
import types

import pytest

from opendbc.car.hyundai.navi_camera import (NaviCameraDistance, camera_profile, raw_from_bytes, route_segment,
                                             VIRTUAL_DISTANCE_TIME)

ALERT_SPOT = 16


def profile(value, offset, path_index=0, profile_type=ALERT_SPOT):
  return value | (offset << 32) | (path_index << 48) | (profile_type << 54)


def camera(limit, offset, kind=1, path_index=0):
  return profile(((limit // 5 + 1) << 4) | kind, offset, path_index)


def segment(path_index, route):
  return (path_index << 13) | (route << 22) | (6 << 24)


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


def test_the_warning_takes_the_camera_of_its_limit_and_counts_it_down():
  nav = NaviCameraDistance()
  assert nav.update(1000.0, True, 60.0) == 0.0, "a warning with no profile yet: no distance"
  assert nav.update(1000.0, True, 60.0, [camera(60, 330)]) == 330.0
  assert nav.update(1100.0, True, 60.0) == 230.0, "the odometer counts it down"
  assert nav.update(1150.0, True, 60.0, [camera(60, 175)]) == 175.0, "a repeat refreshes it"
  assert nav.update(1340.0, True, 60.0) == 1.0, "past it while the warning lasts: held at 1 m"
  assert nav.update(1345.0, False, 0.0) == 0.0
  assert nav.update(1346.0, True, 60.0) == 0.0, "the warning's end retired it"


def test_a_camera_seen_before_the_warning_is_used():
  nav = NaviCameraDistance()
  assert nav.update(0.0, False, 0.0, [camera(80, 900)]) == 0.0, "no warning: nothing to show"
  assert nav.update(500.0, True, 80.0) == 400.0


def test_a_later_camera_of_the_same_limit_is_not_borrowed():
  """Only up to the warning's virtual endpoint (limit x 6 m from its start) plus 40 m."""
  nav = NaviCameraDistance()
  end = 60 * VIRTUAL_DISTANCE_TIME
  assert nav.update(0.0, True, 60.0, [camera(60, int(end) + 60)]) == 0.0
  assert nav.update(0.0, True, 60.0, [camera(60, int(end) + 30)]) == end + 30


def test_another_limit_is_not_this_warning():
  nav = NaviCameraDistance()
  assert nav.update(0.0, True, 50.0, [camera(60, 200)]) == 0.0
  assert nav.update(10.0, True, 60.0) == 190.0, "a new limit starts a new warning"
  assert nav.update(20.0, True, 50.0) == 0.0, "and the 60 is retired with the old one"


def test_recalculating_drops_the_road_ahead_but_not_the_camera_being_shown():
  nav = NaviCameraDistance()
  assert nav.update(0.0, True, 60.0, [camera(60, 300), camera(100, 1500)]) == 300.0
  nav.update(10.0, True, 60.0, segments=[segment(8, 2)])
  assert [cam.limit_kph for cam in nav.cameras] == [60]
  assert nav.update(20.0, True, 60.0) == 280.0


def test_profiles_off_the_route_are_ignored():
  nav = NaviCameraDistance()
  assert nav.update(0.0, True, 60.0, [camera(60, 300, path_index=63)]) == 0.0, "path 63: none"
  nav.update(0.0, True, 60.0, segments=[segment(5, 1)])
  assert nav.update(0.0, True, 60.0, [camera(60, 250, path_index=7)]) == 0.0, "a branch off the route"
  assert nav.update(0.0, True, 60.0, [camera(60, 260, path_index=5)]) == 260.0, "the route"
  nav = NaviCameraDistance()
  nav.update(0.0, False, 0.0, segments=[segment(5, 1)])
  assert nav.update(0.0, True, 60.0, [camera(60, 270, path_index=0)]) == 270.0, "path 0, the main path"


def test_old_cameras_are_forgotten_and_the_list_stays_short():
  nav = NaviCameraDistance()
  nav.update(0.0, False, 0.0, [camera(60, 100)])
  nav.update(131.0, False, 0.0)
  assert nav.cameras == [], "30 m behind"
  nav.update(0.0, False, 0.0, [camera(30 + 5 * (i % 10), 40 + 60 * i) for i in range(40)])
  assert len(nav.cameras) == 32 and nav.cameras[0].target == 40.0


def test_the_can_parser_hands_every_frame_of_a_step(tmp_path, monkeypatch):
  """Through opendbc's parser and the CAN-FD DBC: 0x4BE frames in one step all reach navi_camera, oldest first."""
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
  parser = CANParser(str(dbc), [("NEW_MSG_4BE", float("nan")), ("NEW_MSG_4B9", float("nan"))], 1)
  first, second = camera(60, 330), camera(100, 1400)
  frames = [(0x4BE, first.to_bytes(8, "little"), 1), (0x4BE, second.to_bytes(8, "little"), 1),
            (0x4B9, segment(8, 1).to_bytes(8, "little"), 1)]
  parser.update([(1_000_000_000, frames)])
  values = parser.vl_all["NEW_MSG_4BE"]
  assert [raw_from_bytes(values, k) for k in range(len(values["BYTE_1"]))] == [first, second]
  assert raw_from_bytes(parser.vl_all["NEW_MSG_4B9"], 0) == segment(8, 1)
  parser.update([(1_010_000_000, [])])
  assert parser.can_valid, "optional: never a fault"
