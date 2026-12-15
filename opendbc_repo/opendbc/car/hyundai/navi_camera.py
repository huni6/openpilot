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
the current warning takes the nearest camera of its limit between 30 m behind and a window fixed where the warning
started, so a camera far beyond (a section's end, 2 km on) is not borrowed; the warning's end retires it.
carrot-wip's window is its virtual distance (the limit times 6 m) plus 40 m, which an EV6's head unit outruns
(2026-12-14 logs): it warned of a 100 km/h highway camera 1092 m ahead (640 m window: no distance) and of a 50 km/h
city one 338 m ahead (340 m: matched by 2 m). It warns about 300 m ahead in town and 1 km on a highway, and its
profiles run 30-40 m long, so the window is the warning lead below (at least the virtual distance) plus 80 m.
The nearest is chosen again every step (a nearer profile may come later, the route may settle on another path).
Once the matched camera is passed while the warning lasts (a section, or the next camera right after), it and any
copy of it within 50 m past it go (also one sent again after), and the window starts again from there; the warning's end then leaves that next
camera for its own warning. A recalculation drops the rest and any profile sent at or before it; a new route path drops the
cameras of the old one. On a controlled-access road (0x4A3 LinkClass 1-3) a 30 km/h warning or camera is not one, as
carrot-wip has it. Until a profile matches there is no distance (0). Past the matched camera it is 0 again while the
warning lasts, unless the new window finds the next one: carrot-wip holds 1 m there to keep slowing down, but a
section enforcement keeps the warning on for kilometres past its first camera, and a HUD reading 1 m all that way is
wrong. (The 30-40 m long offsets mean the number may run that much long.)
"""
import math
from dataclasses import dataclass

PROFILE_MSG = "NEW_MSG_4BE"
SEGMENT_MSG = "NEW_MSG_4B9"
PROFILE_TYPE_ALERT_SPOT = 16
CAMERA_KINDS = (0, 1, 2)
MAX_EVENT_DISTANCE = 2500.0      # m; farther profiles are ignored (carrot-wip)
PASSED_EVENT_DISTANCE = 30.0     # m behind before a camera is forgotten
CAMERA_MATCH_MARGIN = 80.0       # m past the warning lead (profiles run 30-40 m long, plus odometer drift)
VIRTUAL_DISTANCE_TIME = 6.0      # carrot's virtual distance: the limit (km/h) times this, in m
CITY_WARNING_LEAD = 600.0        # m; the head unit warns ~300 m ahead in town (2026-12-14, EV6), 500 m as some set it
HIGHWAY_WARNING_LEAD = 1500.0    # m; ~1 km ahead on a highway (2026-12-14, EV6), with room for a longer setting
HIGHWAY_LIMIT_KPH = 80.0         # this limit or a controlled-access road (LinkClass 1-3) counts as a highway
SAME_EVENT_DISTANCE = 20.0       # m; a repeat of a camera already held refreshes it
PASSED_COPY_DISTANCE = 50.0      # m; a camera of the passed one's limit this close past it is a copy of it
MAX_EVENTS = 32
PATH_INDEX_NONE = 63
PATH_INDEX_MAIN = 0
ROUTE_CALCULATED = 1
ROUTE_RECALCULATING = 2
CONTROLLED_ACCESS_LINK_CLASSES = (1, 2, 3)   # 0x4A3 LinkClass: freeway, IC, JC
CONTROLLED_ACCESS_FALSE_LIMIT = 30           # km/h; not a camera on those roads (carrot-wip)


def register_navi_messages(parser) -> None:
  """Add 0x4BE and 0x4B9 to a CAN-FD pt parser from the start (sparse, so monitor_fingerprint's capture window can
  miss them), optional (NaN: never a missing-message fault) and with a pinned 1 Hz rate: left to learn one, a
  fast-learnt rate would tighten the whole bus's timeout (CANParser.bus_timeout takes every message's threshold)."""
  for name in (SEGMENT_MSG, PROFILE_MSG):
    msg = parser.dbc.name_to_msg.get(name)
    if msg is None or msg.address in parser.addresses:
      continue
    parser._add_message(name, math.nan)
    state = parser.message_states[msg.address]
    state.frequency = 1.0
    state.timeout_threshold = 10e9


def navi_frames(parser, name: str) -> list[tuple[int, int]]:
  """This step's frames of an 8-byte BYTE_1..BYTE_8 message as (timestamp ns, raw little-endian payload), oldest
  first: vl_all holds them in order and the parser's timestamp ring ends with theirs."""
  values = parser.vl_all.get(name)
  msg = parser.dbc.name_to_msg.get(name)
  if not values or msg is None or msg.address not in parser.message_states:
    return []
  count = len(values.get("BYTE_1", ()))
  stamps = list(parser.message_states[msg.address].timestamps)
  if count == 0 or count > len(stamps):
    return []
  frames = ((stamp, raw_from_bytes(values, i)) for i, stamp in enumerate(stamps[-count:]))
  return [(stamp, raw) for stamp, raw in frames if raw is not None]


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


def warning_lead(limit_kph: float, on_controlled_access: bool) -> float:
  """How far ahead (m) the head unit may have started warning of a camera of this limit."""
  highway = on_controlled_access or limit_kph >= HIGHWAY_LIMIT_KPH
  return max(limit_kph * VIRTUAL_DISTANCE_TIME, HIGHWAY_WARNING_LEAD if highway else CITY_WARNING_LEAD)


def controlled_access(link_class) -> bool:
  try:
    return int(link_class) in CONTROLLED_ACCESS_LINK_CLASSES
  except (TypeError, ValueError):
    return False


def camera_warning(warning: bool, limit_kph: float, on_controlled_access: bool) -> bool:
  """Whether the head unit's camera warning (0x4A3 MapSource 2, or CAN Navi_HU's flag) is one to show."""
  if not warning or not 0.0 < limit_kph < 255.0:
    return False
  return not (on_controlled_access and round(limit_kph) == CONTROLLED_ACCESS_FALSE_LIMIT)


@dataclass
class _Camera:
  target: float   # odometer, m
  limit_kph: int
  kind: int
  path_index: int


class NaviCameraDistance:
  def __init__(self):
    self.cameras: list[_Camera] = []
    self.route_path: int | None = None
    self.recalculated_at = 0
    self.warning_limit = 0.0
    self.warning_end: float | None = None
    self.warning_passed = False   # the warning's own camera was passed while it lasted: matched is the next one
    self.last_passed: _Camera | None = None   # copies of it may still come in after it was passed
    self.matched: _Camera | None = None

  def update(self, odometer: float, warning: bool, limit_kph: float, profiles=(), segments=(),
             on_controlled_access: bool = False) -> float:
    """The distance (m) to the camera the stock navigation is warning of; 0 while unknown or without a warning.
    warning: camera_warning()'s answer. profiles and segments: this step's 0x4BE and 0x4B9 frames as
    (timestamp ns, raw payload), oldest first."""
    for stamp, raw in segments:
      segment = route_segment(raw)
      if segment is None:
        continue
      path_index, route = segment
      if route == ROUTE_RECALCULATING:
        self.recalculated_at = max(self.recalculated_at, stamp)
        self._keep(lambda camera: False)
        self.route_path = None
      elif route in (0, ROUTE_CALCULATED):
        if path_index != self.route_path:   # the first path after none (a recalculation, the start) too
          self._keep(lambda camera, path=path_index: camera.path_index in (PATH_INDEX_MAIN, path))
        self.route_path = path_index
      else:
        self.route_path = None

    for stamp, raw in profiles:
      profile = camera_profile(raw)
      if profile is None or stamp <= self.recalculated_at or not self._on_path(profile.path_index):
        continue
      if on_controlled_access and profile.limit_kph == CONTROLLED_ACCESS_FALSE_LIMIT:
        continue
      self._add(odometer + profile.offset_m, profile)

    self._keep(lambda camera: camera.target >= odometer - PASSED_EVENT_DISTANCE and
               not (on_controlled_access and camera.limit_kph == CONTROLLED_ACCESS_FALSE_LIMIT))

    if not warning:
      self._end_warning()
      return 0.0
    if abs(limit_kph - self.warning_limit) >= 0.5:
      self._end_warning()
      self.warning_limit = limit_kph
      self.warning_end = odometer + warning_lead(limit_kph, on_controlled_access)
    if self.matched is not None and self.matched.target <= odometer:
      # Passed while the warning lasts (a section, or the next camera right after): drop it and any copy of it
      # just past it (another kind or path, or a repeat that drifted), and give the next camera of this limit a
      # window of its own from here.
      self.last_passed = self.matched
      self.cameras = [camera for camera in self.cameras if camera is not self.last_passed and
                      not self._copy_of_passed(camera)]
      self.matched = None
      self.warning_end = odometer + warning_lead(limit_kph, on_controlled_access)
      self.warning_passed = True
    behind = odometer if self.warning_passed else odometer - PASSED_EVENT_DISTANCE
    end = (self.warning_end if self.warning_end is not None else odometer) + CAMERA_MATCH_MARGIN
    # Chosen again every step, so a nearer profile that comes later, or the route settling on another path, wins.
    # One already shown that the route left behind stays only while nothing on the route takes its place.
    in_window = [camera for camera in self.cameras if abs(camera.limit_kph - limit_kph) < 0.5 and
                 behind <= camera.target <= end and not self._copy_of_passed(camera)]
    on_route = [camera for camera in in_window if self._on_path(camera.path_index)]
    kept = self.matched if any(camera is self.matched for camera in in_window) else None
    self.matched = min(on_route, key=lambda camera: camera.target, default=kept)
    if self.matched is None:
      return 0.0
    remaining = self.matched.target - odometer
    return max(1.0, remaining) if remaining > 0.0 else 0.0

  def _copy_of_passed(self, camera: _Camera) -> bool:
    passed = self.last_passed
    return passed is not None and camera.limit_kph == passed.limit_kph and camera.target <= passed.target + PASSED_COPY_DISTANCE

  def _on_path(self, path_index: int) -> bool:
    if path_index == PATH_INDEX_NONE:
      return False
    return self.route_path is None or path_index in (PATH_INDEX_MAIN, self.route_path)

  def _keep(self, wanted) -> None:
    """Drops the cameras not wanted, except the one the current warning shows (its camera does not move)."""
    self.cameras = [camera for camera in self.cameras if camera is self.matched or wanted(camera)]

  def _add(self, target: float, profile: CameraProfile) -> None:
    for camera in self.cameras:
      if (camera.limit_kph == profile.limit_kph and camera.kind == profile.kind and
          camera.path_index == profile.path_index and abs(camera.target - target) < SAME_EVENT_DISTANCE):
        camera.target = target
        return
    self.cameras.append(_Camera(target, profile.limit_kph, profile.kind, profile.path_index))
    self.cameras.sort(key=lambda camera: camera.target)
    del self.cameras[MAX_EVENTS:]

  def _end_warning(self) -> None:
    # The end of a warning retires its own camera; one taken after passing that is still ahead stays for its own.
    if self.matched is not None and not self.warning_passed:
      self.cameras = [camera for camera in self.cameras if camera is not self.matched]
    self.matched = None
    self.warning_limit = 0.0
    self.warning_end = None
    self.warning_passed = False
