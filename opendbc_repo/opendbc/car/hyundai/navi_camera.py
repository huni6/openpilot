"""Distance to the stock navigation's speed camera, for display only (HUD mode 3, 2026-12-14).

On a Hyundai/Kia CAN-FD car with HDA2 the head unit sends no camera distance in HDA_INFO_4A3: only the limit and
MapSource 2 while it warns of a camera. carrot slows for that warning with a virtual distance (the limit times 6 m,
carState.speedLimitDistance), which a driver reading the HUD sees as a wrong number. The head unit also streams its
road ahead for the HDA ECU (ADASIS v2 style, 8-byte frames):

- 0x4BE NEW_MSG_4BE, a "profile long": PROLONG_VALUE 0|32, PROLONG_OFFSET 32|13 (m ahead, 8191 none),
  PROLONG_PATH_INDEX 48|6 (63 none) and PROLONG_PROFILE_TYPE 54|5, little endian. Type 16 is an alert spot: a camera
  is value (limit / 5 + 1) << 4 | kind with kind 0, 1 or 2 (0xD1: 60 km/h kind 1).
- 0x4B9 NEW_MSG_4B9, a "segment": path index 13|6 and CalculatedRoute 22|2 (1 on a calculated route, 2 recalculating).

This follows carrot-wip's VehicleNaviCanControl (ajouatom, 2026-09-13, checked on its drive logs), kept apart from
the control path: each camera profile becomes an absolute point (odometer + offset) and the odometer counts it down;
the current warning takes the nearest camera of its limit between 30 m behind and the warning's own virtual endpoint
(limit times 6 m from where it started) plus 40 m, so a later camera of the same limit is never borrowed; the warning's
end retires it; a recalculation drops the rest. Until a profile matches there is no distance (0), and a matched one
holds at 1 m while the warning lasts: carrot-wip saw these offsets point 30-40 m past the camera on some cars.
"""
from dataclasses import dataclass

PROFILE_TYPE_ALERT_SPOT = 16
CAMERA_KINDS = (0, 1, 2)
MAX_EVENT_DISTANCE = 2500.0      # m; farther profiles are ignored (carrot-wip)
PASSED_EVENT_DISTANCE = 30.0     # m behind before a camera is forgotten
CAMERA_MATCH_MARGIN = 40.0       # m past the warning's virtual endpoint
VIRTUAL_DISTANCE_TIME = 6.0      # carrot's virtual distance: the limit (km/h) times this, in m
SAME_EVENT_DISTANCE = 20.0       # m; a repeat of a camera already held refreshes it
MAX_EVENTS = 32
PATH_INDEX_NONE = 63
ROUTE_CALCULATED = 1
ROUTE_RECALCULATING = 2


def raw_from_bytes(values: dict, index: int = -1) -> int | None:
  """The 64-bit little-endian payload of an 8-byte frame from its BYTE_1..BYTE_8 signals (one frame of vl_all)."""
  try:
    return sum((int(values[f"BYTE_{i + 1}"][index]) & 0xFF) << (8 * i) for i in range(8))
  except (KeyError, IndexError, TypeError, ValueError):
    return None


@dataclass(frozen=True)
class CameraProfile:
  limit_kph: int
  kind: int
  offset_m: int
  path_index: int


def camera_profile(raw: int) -> CameraProfile | None:
  """A 0x4BE frame as a camera ahead, else None."""
  value = raw & 0xFFFFFFFF
  offset = (raw >> 32) & 0x1FFF
  path_index = (raw >> 48) & 0x3F
  profile_type = (raw >> 54) & 0x1F
  if profile_type != PROFILE_TYPE_ALERT_SPOT or not 0 < value <= 0x1FF or not 0 < offset <= MAX_EVENT_DISTANCE:
    return None
  kind, speed_code = value & 0xF, value >> 4
  if kind not in CAMERA_KINDS or not 1 < speed_code <= 31:
    return None
  return CameraProfile((speed_code - 1) * 5, kind, offset, path_index)


def route_segment(raw: int) -> tuple[int, int] | None:
  """A 0x4B9 frame as (path index, CalculatedRoute); None for the all-FF padding after a sparse route update."""
  if raw == 0xFFFFFFFFFFFFFFFF:
    return None
  return (raw >> 13) & 0x3F, (raw >> 22) & 0x3


@dataclass
class _Camera:
  target: float   # odometer, m
  limit_kph: int
  kind: int


class NaviCameraDistance:
  def __init__(self):
    self.cameras: list[_Camera] = []
    self.route_path: int | None = None
    self.warning_limit = 0.0
    self.warning_end: float | None = None
    self.matched: _Camera | None = None

  def update(self, odometer: float, warning: bool, limit_kph: float, profiles=(), segments=()) -> float:
    """The distance (m) to the camera the stock navigation is warning of; 0 while unknown or without a warning.
    profiles and segments are this step's raw 0x4BE and 0x4B9 payloads, oldest first."""
    for raw in segments:
      segment = route_segment(raw)
      if segment is None:
        continue
      path_index, route = segment
      if route == ROUTE_RECALCULATING:
        self.cameras = [camera for camera in self.cameras if camera is self.matched]
      self.route_path = path_index if route in (0, ROUTE_CALCULATED) else None

    for raw in profiles:
      profile = camera_profile(raw)
      if profile is not None and self._on_path(profile.path_index):
        self._add(odometer + profile.offset_m, profile.limit_kph, profile.kind)

    self.cameras = [camera for camera in self.cameras
                    if camera.target >= odometer - PASSED_EVENT_DISTANCE or camera is self.matched]

    if not (warning and limit_kph > 0.0):
      self._end_warning()
      return 0.0
    if abs(limit_kph - self.warning_limit) >= 0.5:
      self._end_warning()
      self.warning_limit = limit_kph
      self.warning_end = odometer + limit_kph * VIRTUAL_DISTANCE_TIME
    if self.matched is None:
      end = (self.warning_end if self.warning_end is not None else odometer) + CAMERA_MATCH_MARGIN
      candidates = [camera for camera in self.cameras if abs(camera.limit_kph - limit_kph) < 0.5 and
                    odometer - PASSED_EVENT_DISTANCE <= camera.target <= end]
      self.matched = min(candidates, key=lambda camera: camera.target, default=None)
    return 0.0 if self.matched is None else max(1.0, self.matched.target - odometer)

  def _on_path(self, path_index: int) -> bool:
    if path_index == PATH_INDEX_NONE:
      return False
    return self.route_path is None or path_index in (0, self.route_path)

  def _add(self, target: float, limit_kph: int, kind: int) -> None:
    for camera in self.cameras:
      if camera.limit_kph == limit_kph and camera.kind == kind and abs(camera.target - target) < SAME_EVENT_DISTANCE:
        camera.target = target
        return
    self.cameras.append(_Camera(target, limit_kph, kind))
    self.cameras.sort(key=lambda camera: camera.target)
    del self.cameras[MAX_EVENTS:]

  def _end_warning(self) -> None:
    if self.matched is not None:
      self.cameras = [camera for camera in self.cameras if camera is not self.matched]
    self.matched = None
    self.warning_limit = 0.0
    self.warning_end = None
