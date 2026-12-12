"""Raylib drawing for HUD layout 3 (ClusterHudDisplayMode 3), mixed into ClusterUiRenderer.

What to show and where lives in cluster_layout3.py; this file turns it into raylib calls. Gradients are quads with
per-vertex colours on a grid of the design's gradient stops. Filled shapes go through rlgl triangles that are always
wound the way raylib draws its own 2D shapes (negative screen-space cross product), so back-face culling on the comma
GPU cannot drop them after a batch flush. Ported from WIP-FR without the alert banner (no comma event in the middle).
"""
from __future__ import annotations

import math
import time
from pathlib import Path

import pyray as rl

try:
  import cluster_layout3 as L3
  from cluster_models import ClusterUiState
except ModuleNotFoundError:
  from openpilot.selfdrive.carrot.cluster import cluster_layout3 as L3
  from openpilot.selfdrive.carrot.cluster.cluster_models import ClusterUiState

FONT_DIR = Path(__file__).resolve().parents[2] / "assets" / "fonts" / "asta"
# weight -> (file, has Hangul). Static cuts of Asta Sans's variable font (fonts/asta/make_static_cuts.py); the
# Latin-only ones, and Regular, with tabular digits.
L3_FONT_FILES = {
  "regular": ("AstaSans-Regular.ttf", True),
  "medium": ("AstaSans-Medium.ttf", False),
  "semibold": ("AstaSans-SemiBold.ttf", True),
  "semibold_num": ("AstaSans-SemiBold-Tnum.ttf", False),
  "bold": ("AstaSans-Bold.ttf", False),
}
L3_FONT_BASE = 80
L3_FONT_BASE_BIG = 200    # the 156 px speed
L3_BIG_SIZE = 90.0
L3_FONT_MAX_CODEPOINTS = 1200
# raylib sizes a font so ascent+descent fills the size; CSS sizes the em. Asta Sans: (952+241)/1000.
L3_EM_TO_RAYLIB = (952 + 241) / 1000
L3_ASCENT = 952 / (952 + 241)
LATIN = frozenset(range(0x20, 0x7F))

# The raw cffi rlgl calls: pyray's Python wrappers cost ~1 us per call, and a frame emits thousands of vertices.
_RL_RAW = getattr(rl, "rl", None)
_COLOR4UB = getattr(_RL_RAW, "rlColor4ub", None) or rl.rl_color4ub
_VERTEX2F = getattr(_RL_RAW, "rlVertex2f", None) or rl.rl_vertex2f


def _emit_tri(p1, p2, p3, c1, c2, c3) -> None:
  """One filled triangle, wound like raylib's own 2D shapes (negative cross product in y-down screen space) so
  back-face culling never drops it; degenerate triangles are skipped."""
  cross = (p2[0] - p1[0]) * (p3[1] - p1[1]) - (p2[1] - p1[1]) * (p3[0] - p1[0])
  if cross > 0.0:
    p2, p3, c2, c3 = p3, p2, c3, c2
  elif cross == 0.0:
    return
  _COLOR4UB(c1[0], c1[1], c1[2], c1[3])
  _VERTEX2F(p1[0], p1[1])
  _COLOR4UB(c2[0], c2[1], c2[2], c2[3])
  _VERTEX2F(p2[0], p2[1])
  _COLOR4UB(c3[0], c3[1], c3[2], c3[3])
  _VERTEX2F(p3[0], p3[1])


def _oy(y: float) -> float:
  """Design y (462 px stage) to panel y (480 px)."""
  return y + L3.CONTENT_Y


class Layout3DrawMixin:
  # --- fonts -------------------------------------------------------------------------------------------------------
  def _l3_font(self, weight: str, text: str, big: bool = False):
    codepoints = {ord(ch) for ch in text if ord(ch) >= 0x20}
    file_name, full = L3_FONT_FILES.get(weight, L3_FONT_FILES["regular"])
    if not full and not codepoints <= LATIN:
      weight = "semibold" if weight in ("semibold_num", "bold") else "regular"
      file_name, full = L3_FONT_FILES[weight]
    fonts = self.__dict__.setdefault("_l3_fonts", {})
    key = (weight, big)
    entry = fonts.get(key)
    if entry is not None and codepoints <= entry[0]:
      return entry[1]
    path = FONT_DIR / file_name
    if not path.exists():
      return self._ambient_font("medium")
    wanted = set(LATIN) | codepoints | set(L3.fixed_codepoints())
    if entry is not None and len(entry[0]) + len(wanted) <= L3_FONT_MAX_CODEPOINTS:
      wanted |= entry[0]
    ordered = sorted(wanted)
    try:
      buffer = rl.ffi.new("int[]", ordered)
      font = rl.load_font_ex(str(path), L3_FONT_BASE_BIG if big else L3_FONT_BASE,
                             rl.ffi.cast("int *", buffer), len(ordered))
      if font.texture.id <= 0:
        rl.unload_font(font)
        return self._ambient_font("medium")
      rl.set_texture_filter(font.texture, rl.TextureFilter.TEXTURE_FILTER_BILINEAR)
    except Exception as exc:
      print(f"Layout 3 font load failed for {file_name}: {exc}")
      return self._ambient_font("medium")
    if entry is not None:
      # Text already queued this frame still points at the old glyph texture: draw it before freeing that texture.
      flush = getattr(rl, "rl_draw_render_batch_active", None)
      if flush is not None:
        flush()
      rl.unload_font(entry[1])
    fonts[key] = (frozenset(ordered), font)
    self._text_measure_cache.clear()
    return font

  def _close_layout3_resources(self) -> None:
    fonts = self.__dict__.get("_l3_fonts") or {}
    for _codepoints, font in fonts.values():
      try:
        rl.unload_font(font)
      except Exception:
        pass
    fonts.clear()
    cover = self.__dict__.pop("_l3_cover", None)
    if cover is not None and cover[1] is not None:
      try:
        rl.unload_texture(cover[1])
      except Exception:
        pass
    self.__dict__.pop("_l3_anim", None)

  def _l3_measure(self, text: str, size: float, weight: str, spacing_em: float = 0.0) -> tuple[float, float]:
    if not text:
      return 0.0, 0.0
    big = size >= L3_BIG_SIZE
    font = self._l3_font(weight, text, big)
    return self._measure_text_with_font(font, text, size * L3_EM_TO_RAYLIB, spacing_em * size)

  def _l3_text(self, text: str, x: float, cy: float, size: float, color, weight: str = "regular",
               anchor: str = "center", spacing_em: float = 0.0) -> float:
    """Text whose CSS line box is centred on cy (the raylib box is the content area, centred the same way)."""
    if not text or color[3] <= 0:
      return 0.0
    big = size >= L3_BIG_SIZE
    font = self._l3_font(weight, text, big)
    draw_size = size * L3_EM_TO_RAYLIB
    spacing = spacing_em * size
    width, height = self._measure_text_with_font(font, text, draw_size, spacing)
    draw_x = x - width * 0.5 if anchor == "center" else (x - width if anchor == "right" else x)
    rl.draw_text_ex(font, text, rl.Vector2(draw_x, cy - height * 0.5), draw_size, spacing, rl.Color(*color))
    return width

  def _l3_text_baseline(self, text: str, x: float, baseline: float, size: float, color, weight: str,
                        spacing_em: float = 0.0) -> float:
    if not text:
      return 0.0
    draw_size = size * L3_EM_TO_RAYLIB
    font = self._l3_font(weight, text, size >= L3_BIG_SIZE)
    spacing = spacing_em * size
    width, _ = self._measure_text_with_font(font, text, draw_size, spacing)
    rl.draw_text_ex(font, text, rl.Vector2(x, baseline - draw_size * L3_ASCENT), draw_size, spacing, rl.Color(*color))
    return width

  # --- shapes ------------------------------------------------------------------------------------------------------
  def _l3_now(self) -> float:
    return time.monotonic()

  def _l3_begin(self, triangles: int) -> None:
    rl.rl_check_render_batch_limit(triangles * 3)
    rl.rl_begin(rl.RL_TRIANGLES)

  def _l3_rounded(self, x, y, w, h, radius, fill=None, line=None, line_width: float = 1.0) -> None:
    rect = rl.Rectangle(x, y, w, h)
    roundness = min(1.0, 2.0 * radius / max(1.0, min(w, h)))
    if fill is not None:
      self._draw_rounded_rect_safe(rect, roundness, 24, rl.Color(*fill))
    if line is not None:
      self._draw_rounded_rect_lines_safe(rect, roundness, 24, line_width, rl.Color(*line))

  def _l3_pill(self, x, y, w, h, fill=None) -> None:
    r = h * 0.5
    left, right = rl.Vector2(x + r, y + r), rl.Vector2(x + w - r, y + r)
    c = rl.Color(*fill)
    rl.draw_circle_sector(left, r, 90.0, 270.0, 32, c)
    rl.draw_circle_sector(right, r, -90.0, 90.0, 32, c)
    rl.draw_rectangle_rec(rl.Rectangle(x + r, y, max(0.0, w - 2 * r), h), c)

  def _l3_fan(self, center, points, center_color, edge_colors) -> None:
    """A convex (or star-shaped around center) polygon as a triangle fan."""
    n = len(points)
    if n < 2:
      return
    self._l3_begin(n)
    for i in range(n):
      j = (i + 1) % n
      _emit_tri(center, points[i], points[j], center_color, edge_colors[i], edge_colors[j])
    rl.rl_end()

  # --- gradients ---------------------------------------------------------------------------------------------------
  def _l3_grid(self, xs, ys, color_at) -> None:
    """Quads over a grid of x and y positions, each corner coloured by color_at(x, y)."""
    if len(xs) < 2 or len(ys) < 2:
      return
    colors = [[color_at(x, y) for x in xs] for y in ys]
    if all(c[3] <= 0 for row in colors for c in row):
      return
    rl.rl_check_render_batch_limit((len(xs) - 1) * (len(ys) - 1) * 6)
    rl.rl_begin(rl.RL_TRIANGLES)
    for j in range(len(ys) - 1):
      for i in range(len(xs) - 1):
        p00, p10 = (xs[i], ys[j]), (xs[i + 1], ys[j])
        p01, p11 = (xs[i], ys[j + 1]), (xs[i + 1], ys[j + 1])
        c00, c10, c01, c11 = colors[j][i], colors[j][i + 1], colors[j + 1][i], colors[j + 1][i + 1]
        _emit_tri(p00, p10, p11, c00, c10, c11)
        _emit_tri(p00, p11, p01, c00, c11, c01)
    rl.rl_end()

  def _l3_linear(self, x, y, w, h, stops, horizontal: bool, reverse: bool = False, alpha: float = 1.0) -> None:
    """A CSS linear-gradient over a box: horizontal runs left to right (right to left when reversed), vertical
    top to bottom (bottom to top when reversed)."""
    fracs = sorted({0.0, 1.0, *(f for f, _ in stops)})

    def color(px, py):
      f = (px - x) / w if horizontal else (py - y) / h
      return L3.with_alpha(L3.stop_color(stops, 1.0 - f if reverse else f), alpha)

    if horizontal:
      xs = [x + (1.0 - f if reverse else f) * w for f in fracs]
      self._l3_grid(sorted(xs), [y, y + h], color)
    else:
      ys = [y + (1.0 - f if reverse else f) * h for f in fracs]
      self._l3_grid([x, x + w], sorted(ys), color)

  def _l3_radial(self, cx, cy, rx, ry, stops, a0: float, a1: float, alpha: float = 1.0, segments: int = 40) -> None:
    """A CSS radial-gradient ellipse (stops along the radius) over the angles a0..a1 (degrees, y down)."""
    fracs = sorted({0.0, 1.0, *(f for f, _ in stops)})
    angles = [math.radians(a0 + (a1 - a0) * i / segments) for i in range(segments + 1)]
    rings = [[(cx + rx * f * math.cos(a), cy + ry * f * math.sin(a)) for a in angles] for f in fracs]
    colors = [L3.with_alpha(L3.stop_color(stops, f), alpha) for f in fracs]
    if all(c[3] <= 0 for c in colors):
      return
    rl.rl_check_render_batch_limit(len(fracs) * segments * 6)
    rl.rl_begin(rl.RL_TRIANGLES)
    for k in range(len(fracs) - 1):
      inner, outer, ci, co = rings[k], rings[k + 1], colors[k], colors[k + 1]
      for i in range(segments):
        if fracs[k] == 0.0:
          _emit_tri((cx, cy), outer[i], outer[i + 1], ci, co, co)
        else:
          _emit_tri(inner[i], outer[i], outer[i + 1], ci, co, co)
          _emit_tri(inner[i], outer[i + 1], inner[i + 1], ci, co, ci)
    rl.rl_end()

  # --- frame -------------------------------------------------------------------------------------------------------
  def _draw_layout3(self, state: ClusterUiState) -> None:
    anim = self.__dict__.get("_l3_anim")
    if anim is None:
      anim = self.__dict__["_l3_anim"] = L3.Layout3Animator()
    now = self._l3_now()
    view = anim.update(state, now, bool(getattr(self, "is_metric", True)))
    rl.clear_background(rl.Color(*L3.BG))
    self._l3_scale = (self.width / L3.DESIGN_W, self.height / L3.PANEL_H)
    rl.rl_push_matrix()
    rl.rl_scalef(self._l3_scale[0], self._l3_scale[1], 1.0)
    try:
      for name, fn in (("l3.engage", self._l3_engage), ("l3.bsd", self._l3_bsd), ("l3.left", self._l3_left),
                       ("l3.sign", self._l3_sign), ("l3.clock", self._l3_clock), ("l3.music", self._l3_music),
                       ("l3.curtain", self._l3_curtain)):
        self._draw_ambient_step(name, lambda fn=fn: fn(state, view))
      # no alert banner: this screen shows no comma event in the middle
    finally:
      rl.rl_pop_matrix()

  def _l3_engage(self, state: ClusterUiState, view: L3.Layout3View) -> None:
    if view.engage <= 0.0:
      return
    bottom = L3.PANEL_H
    top = bottom - L3.ENGAGE_H
    self._l3_linear(0.0, top, L3.DESIGN_W, L3.ENGAGE_H, L3.ENGAGE_LINEAR, horizontal=False, reverse=True,
                    alpha=view.engage)
    self._l3_radial(L3.DESIGN_W * 0.5, bottom, *L3.ENGAGE_RADII, L3.ENGAGE_RADIAL, 180.0, 360.0, view.engage, 64)
    self._l3_linear(0.0, bottom - 2.0, L3.DESIGN_W, 2.0, L3.ENGAGE_LINE, horizontal=True, alpha=view.engage)

  def _l3_bsd(self, state: ClusterUiState, view: L3.Layout3View) -> None:
    for side, opacity in (("left", view.bsd_left), ("right", view.bsd_right)):
      if opacity <= 0.0:
        continue
      left = side == "left"
      x = 0.0 if left else L3.DESIGN_W - L3.BSD_W
      edge = 0.0 if left else L3.DESIGN_W
      angles = (-90.0, 90.0) if left else (90.0, 270.0)
      cy = L3.PANEL_H * 0.5
      if view.collision and view.signal_side == side:
        self._l3_radial(edge, cy, *L3.COLLISION_RADII, L3.COLLISION_RADIAL, *angles, opacity)
        self._l3_linear(x, 0.0, L3.BSD_W, L3.PANEL_H, L3.COLLISION_LINEAR, horizontal=True, reverse=not left,
                        alpha=opacity)
      else:
        self._l3_linear(x, 0.0, L3.BSD_W, L3.PANEL_H, L3.BSD_HORIZON_LINEAR, horizontal=True, reverse=not left,
                        alpha=opacity)
        self._l3_radial(edge, cy, *L3.BSD_HORIZON_RADII, L3.BSD_HORIZON_RADIAL, *angles, opacity)

  def _l3_left(self, state: ClusterUiState, view: L3.Layout3View) -> None:
    metric = bool(getattr(self, "is_metric", True))
    speed = L3.display_speed(state, metric)
    sign = L3.safety_sign(state, metric)
    over = L3.overspeed(state, metric)
    self._l3_text(str(speed), L3.LEFT_CX, _oy(L3.SPEED_CY), 156.0, L3.OVERSPEED if over else L3.WHITE, "regular",
                  spacing_em=-0.04)

    on = L3.cruise_on(state)
    cruise = L3.to_display(state.cruise_kph, metric)
    self._l3_text(str(cruise) if cruise is not None else "--", L3.LEFT_CX, _oy(L3.CRUISE_CY), 52.0,
                  L3.ACCENT if on else L3.CRUISE_OFF, "medium", spacing_em=-0.02)

    # 0..200 bar: track, set-speed headroom, speed fill, camera notch, set-speed marker
    x0, w, y, h = L3.LEFT_X, L3.LEFT_W, _oy(L3.BAR_Y), L3.BAR_H
    r = h * 0.5
    self._l3_pill(x0, y, w, h, fill=L3.TRACK)
    spd_x = x0 + w * L3.gauge_fraction(speed)
    set_x = x0 + w * L3.gauge_fraction(cruise)
    if on and cruise is not None and speed < cruise and set_x - spd_x > 0.5:
      head = L3.with_alpha(L3.ACCENT, 0.30)
      body_w = max(0.0, set_x - spd_x - r)
      if body_w > 0.0:
        rl.draw_rectangle_rec(rl.Rectangle(spd_x, y, body_w, h), rl.Color(*head))
      rl.draw_circle_sector(rl.Vector2(spd_x + body_w, y + r), r, -90.0, 90.0, 16, rl.Color(*head))
    if spd_x - x0 > 0.5:
      self._l3_pill(x0, y, max(h, spd_x - x0), h, fill=L3.OVERSPEED if over else L3.ACCENT)
    if sign is not None and sign.limit is not None:
      lim_x = x0 + w * L3.gauge_fraction(sign.limit)
      rl.draw_rectangle_rec(rl.Rectangle(lim_x - 1.75, y + r - 7.0, 3.5, 14.0), rl.Color(*L3.DANGER))
    if cruise is not None:
      marker = L3.WHITE if on else L3.with_alpha(L3.WHITE, 0.24)
      self._l3_rounded(set_x - 2.0, y + r - 7.0, 4.0, 14.0, 1.0, fill=marker)

    ty = _oy(L3.TICK_Y) + 6.0
    for value, fx, anchor in ((0, 0.0, "left"), (50, 0.25, "center"), (100, 0.5, "center"), (150, 0.75, "center"),
                              (200, 1.0, "right")):
      self._l3_text(str(value), x0 + w * fx, ty, 12.0, L3.TICK_TEXT, "medium", anchor=anchor)

    for (px, py, pw, ph), active in zip(L3.pill_rects(), L3.gap_pills(state), strict=True):
      self._l3_pill(px, _oy(py), pw, ph, fill=L3.ACCENT if active else L3.TRACK)

  def _l3_sign(self, state: ClusterUiState, view: L3.Layout3View) -> None:
    metric = bool(getattr(self, "is_metric", True))
    sign, a = view.sign, view.sign_alpha
    if sign is None or a <= 0.0:
      return
    cx, cy = L3.CAM_CX, _oy(L3.SPEED_CY)
    if sign.style == "caution":
      self._l3_caution(sign, cx, cy, a)
    else:
      self._l3_round_sign(sign, cx, cy, a)
    if sign.distance_m is None:
      # no distance (the car's own navigation): the caption takes the distance's row
      if sign.caption:
        self._l3_text(sign.caption, cx, _oy(L3.CRUISE_CY), L3.CAPTION_SIZE, L3.over_bg(L3.TEXT_MUTED, a), "semibold")
      return
    value, unit = L3.distance_text(sign.distance_m, metric)
    big_w, _ = self._l3_measure(value, 48.0, "semibold_num", -0.025)
    unit_w, _ = self._l3_measure(unit, 34.0, "medium")
    gap = 2.0
    x = cx - (big_w + gap + unit_w) * 0.5
    baseline = _oy(L3.CRUISE_CY) + (L3_ASCENT - 0.5) * 48.0 * L3_EM_TO_RAYLIB
    white = L3.over_bg(L3.WHITE, a)
    x += self._l3_text_baseline(value, x, baseline, 48.0, white, "semibold_num", -0.025) + gap
    self._l3_text_baseline(unit, x, baseline, 34.0, white, "medium")
    if sign.caption:
      self._l3_text(sign.caption, cx, _oy(L3.CAPTION_CY), L3.CAPTION_SIZE, L3.over_bg(L3.TEXT_MUTED, a), "semibold")

  @staticmethod
  def _l3_weight(text: str) -> str:
    return "bold" if all(ord(ch) < 0x80 for ch in text) else "semibold"

  def _l3_fit_text(self, text: str, cx: float, cy: float, size: float, max_w: float, color) -> None:
    """A label shrunk until it fits max_w."""
    weight = self._l3_weight(text)
    width, _ = self._l3_measure(text, size, weight, -0.02)
    if width > max_w > 0.0:
      size *= max_w / width
    self._l3_text(text, cx, cy, size, color, weight, spacing_em=-0.02)

  def _l3_round_sign(self, sign: L3.SafetySign, cx: float, cy: float, a: float) -> None:
    ring = L3.INFO_RING if sign.style == "info" else L3.SIGN_RING
    rl.draw_circle_v(rl.Vector2(cx, cy), L3.SIGN_R, rl.Color(*L3.over_bg(ring, a)))
    inner = L3.SIGN_R - L3.SIGN_RING_W
    rl.draw_circle_v(rl.Vector2(cx, cy), inner, rl.Color(*L3.over_bg(L3.WHITE, a)))
    ink = L3.over_bg(L3.SIGN_TEXT, a)
    if sign.style == "limit":
      text = str(sign.limit)
      self._l3_text(text, cx, cy, L3.limit_font_size(text), ink, "bold", spacing_em=-0.05)
      return
    if not sign.label:   # a pictogram alone, large
      if sign.icon == "signal":
        self._l3_signal_icon(cx, cy, 0.92, a)
      elif sign.icon == "camera":
        self._l3_camera_icon(cx, cy, 1.9, a)
      return
    if sign.icon:        # a small pictogram over the label, as TMAP's enforcement signs
      if sign.icon == "camera":
        self._l3_camera_icon(cx, cy - 21.0, 1.0, a)
      else:
        self._l3_signal_icon(cx, cy - 21.0, 0.55, a)
      size = 34.0 if len(sign.label) <= 3 and self._l3_weight(sign.label) == "bold" else 26.0
      self._l3_fit_text(sign.label, cx, cy + 14.0, size, 2.0 * math.sqrt(inner ** 2 - 26.0 ** 2) - 8.0, ink)
    else:                # a label alone ("P", "LPG", "터널")
      size = 64.0 if len(sign.label) == 1 else 36.0 if len(sign.label) <= 3 else 28.0
      self._l3_fit_text(sign.label, cx, cy, size, 2.0 * inner - 16.0, ink)

  def _l3_polygon(self, points, color) -> None:
    n = len(points)
    center = (sum(p[0] for p in points) / n, sum(p[1] for p in points) / n)
    self._l3_fan(center, list(points), color, [color] * n)

  def _l3_round_triangle(self, cx: float, cy: float, inset: float, radius: float, color) -> None:
    """The warning triangle shrunk by inset, its corners rounded by radius (the inner triangle grown by radius)."""
    pts = L3.triangle_points(cx, cy, inset + radius)
    self._l3_polygon(pts, color)
    self._l3_begin(6)
    for i in range(3):
      (x1, y1), (x2, y2) = pts[i], pts[(i + 1) % 3]
      length = math.hypot(x2 - x1, y2 - y1) or 1.0
      nx, ny = (y2 - y1) / length, -(x2 - x1) / length   # outward for this winding (apex, right, left)
      q1, q2 = (x1 + nx * radius, y1 + ny * radius), (x2 + nx * radius, y2 + ny * radius)
      _emit_tri((x1, y1), (x2, y2), q2, color, color, color)
      _emit_tri((x1, y1), q2, q1, color, color, color)
    rl.rl_end()
    for x, y in pts:
      rl.draw_circle_v(rl.Vector2(x, y), radius, rl.Color(*color))

  def _l3_caution(self, sign: L3.SafetySign, cx: float, cy: float, a: float) -> None:
    self._l3_round_triangle(cx, cy, 0.0, 9.0, L3.over_bg(L3.SIGN_RING, a))
    inset = 11.0
    self._l3_round_triangle(cx, cy, inset, 4.0, L3.over_bg(L3.CAUTION_FILL, a))
    ink = L3.over_bg(L3.SIGN_INK, a)
    if sign.icon == "bump":
      self._l3_bump_icon(cx, cy + 22.0, a)
    elif sign.icon == "signal_v":
      self._l3_signal_icon(cx, cy + 12.0, 0.62, a, vertical=True)
    elif sign.icon == "!":
      top = cy - 22.0 if sign.label else cy - 14.0
      self._l3_rounded(cx - 4.0, top - 16.0, 8.0, 26.0, 4.0, fill=ink)
      rl.draw_circle_v(rl.Vector2(cx, top + 18.0), 4.5, rl.Color(*ink))
    if sign.label:
      y = cy + 30.0
      self._l3_fit_text(sign.label, cx, y, 22.0, L3.triangle_width_at(cx, cy, y - 9.0, inset + 4.0) - 6.0, ink)

  def _l3_camera_icon(self, cx: float, cy: float, scale: float, a: float) -> None:
    """A video camera, as TMAP's enforcement signs: a body with two lenses and a lens hood to the right."""
    bw, bh = 26.0 * scale, 17.0 * scale
    x = cx - (bw + 8.0 * scale) * 0.5
    self._l3_rounded(x, cy - bh * 0.5, bw, bh, 3.0 * scale, fill=L3.over_bg(L3.SIGN_INK, a))
    hood = x + bw - 1.0
    self._l3_polygon(((hood, cy - 2.5 * scale), (hood + 9.0 * scale, cy - 8.0 * scale),
                      (hood + 9.0 * scale, cy + 8.0 * scale), (hood, cy + 2.5 * scale)), L3.over_bg(L3.SIGN_INK, a))
    white = rl.Color(*L3.over_bg(L3.WHITE, a))
    for fx in (0.32, 0.68):
      rl.draw_circle_v(rl.Vector2(x + bw * fx, cy), 3.4 * scale, white)

  def _l3_signal_icon(self, cx: float, cy: float, scale: float, a: float, vertical: bool = False) -> None:
    """A traffic light: red, amber and green lamps in a dark housing."""
    long_, short = 84.0 * scale, 34.0 * scale
    w, h = (short, long_) if vertical else (long_, short)
    self._l3_rounded(cx - w * 0.5, cy - h * 0.5, w, h, short * 0.5, fill=L3.over_bg(L3.SIGN_INK, a))
    for i, lamp in enumerate(L3.SIGNAL_LAMPS):
      offset = (i - 1) * long_ * 0.3
      pos = rl.Vector2(cx, cy + offset) if vertical else rl.Vector2(cx + offset, cy)
      rl.draw_circle_v(pos, short * 0.31, rl.Color(*L3.over_bg(lamp, a)))

  def _l3_bump_icon(self, cx: float, base: float, a: float) -> None:
    """A speed bump: a hump on the road line."""
    ink = L3.over_bg(L3.SIGN_INK, a)
    rx, ry, n = 30.0, 22.0, 20
    arc = [(cx + rx * math.cos(math.pi * i / n), base - ry * math.sin(math.pi * i / n)) for i in range(n + 1)]
    self._l3_fan((cx, base), arc, ink, [ink] * len(arc))
    rl.draw_rectangle_rec(rl.Rectangle(cx - 44.0, base, 88.0, 5.0), rl.Color(*ink))

  def _l3_clock(self, state: ClusterUiState, view: L3.Layout3View) -> None:
    text = L3.clock_text(self._l3_epoch())
    self._l3_text(text, L3.DESIGN_W * 0.5, _oy(L3.CLOCK_CY), 42.0, L3.WHITE, "regular", spacing_em=0.03)

  def _l3_epoch(self) -> float | None:
    return None   # now (tests pin a time)

  def _l3_music(self, state: ClusterUiState, view: L3.Layout3View) -> None:
    song = L3.music(state)
    if song is None:
      return
    title, artist = song
    cx = L3.MUSIC_CX
    x, y, size = cx - L3.COVER * 0.5, _oy(L3.COVER_Y), L3.COVER
    for i, spread in enumerate((18.0, 12.0, 7.0, 3.0)):  # box-shadow: 0 14px 36px rgba(0,0,0,0.55)
      self._l3_rounded(x - spread, y + 14.0 - spread, size + 2 * spread, size + 2 * spread, 16.0 + spread,
                       fill=(0, 0, 0, 22 + 10 * i))
    texture = self._l3_cover_texture(state.phone_media)
    if texture is not None:
      rl.draw_texture_pro(texture, rl.Rectangle(0, 0, texture.width, texture.height), rl.Rectangle(x, y, size, size),
                          rl.Vector2(0, 0), 0.0, rl.WHITE)
    else:
      self._l3_placeholder_cover(x, y, size)
    self._l3_rounded(x, y, size, size, 16.0, line=L3.COVER_LINE, line_width=1.0)
    self._l3_marquee(title, cx, _oy(L3.TITLE_CY), L3.TITLE_SIZE, L3.WHITE, "semibold", view.t)
    self._l3_marquee(artist, cx, _oy(L3.ARTIST_CY), L3.ARTIST_SIZE, L3.TEXT_MUTED, "regular", view.t)

  def _l3_placeholder_cover(self, x, y, size) -> None:
    top, bottom = (51, 65, 85, 255), (15, 23, 42, 255)   # #334155 -> #0F172A
    self._l3_rounded(x, y, size, size, 16.0, fill=bottom)
    self._l3_linear(x + 6.0, y + 6.0, size - 12.0, size - 12.0, ((0.0, top), (1.0, bottom)), horizontal=False)
    self._l3_rounded(x + 16.0, y + 16.0, size - 32.0, size - 32.0, 18.0, line=(226, 232, 240, 56), line_width=2.2)
    # a note: head and stem
    rl.draw_circle_v(rl.Vector2(x + size * 0.44, y + size * 0.66), size * 0.07, rl.Color(226, 232, 240, 230))
    rl.draw_rectangle_rec(rl.Rectangle(x + size * 0.44 + size * 0.055, y + size * 0.30, size * 0.03, size * 0.37),
                          rl.Color(226, 232, 240, 230))
    rl.draw_rectangle_rec(rl.Rectangle(x + size * 0.44 + size * 0.055, y + size * 0.30, size * 0.12, size * 0.04),
                          rl.Color(226, 232, 240, 230))

  def _l3_marquee(self, text: str, cx: float, cy: float, size: float, color, weight: str, t: float) -> None:
    if not text:
      return
    width, _ = self._l3_measure(text, size, weight)
    offset = L3.marquee(width, L3.MUSIC_W, t)
    if offset is None:
      self._l3_text(text, cx, cy, size, color, weight)
      return
    left = cx - L3.MUSIC_W * 0.5
    sx, sy = self._l3_scale
    line_h = size * 1.3
    rl.begin_scissor_mode(int(round(left * sx)), int(round((cy - line_h * 0.5) * sy)),
                          int(round(L3.MUSIC_W * sx)), int(round(line_h * sy)))
    try:
      self._l3_text(text, left + offset, cy, size, color, weight, anchor="left")
      self._l3_text(text, left + offset + width + L3.MARQUEE_GAP, cy, size, color, weight, anchor="left")
      # the design's 7% fade at both ends of a scrolling line
      fade = L3.MUSIC_W * 0.07
      bg = L3.BG
      self._l3_linear(left, cy - line_h * 0.5, fade, line_h, ((0.0, bg), (1.0, L3.with_alpha(bg, 0.0))), True)
      self._l3_linear(left + L3.MUSIC_W - fade, cy - line_h * 0.5, fade, line_h,
                      ((0.0, L3.with_alpha(bg, 0.0)), (1.0, bg)), True)
    finally:
      rl.end_scissor_mode()

  def _l3_cover_texture(self, media):
    """The phone's album art at the cover's size with its 16 px corners, kept until the art changes."""
    art = media.art_base64 if media is not None else ""
    if not art:
      return None
    art_hash = media.art_hash or str(hash(art))
    cached = self.__dict__.get("_l3_cover")
    if cached is not None and cached[0] == art_hash:
      return cached[1]
    if cached is not None and cached[1] is not None:
      flush = getattr(rl, "rl_draw_render_batch_active", None)
      if flush is not None:
        flush()
      rl.unload_texture(cached[1])
    texture = None
    try:
      from cluster_renderer import decode_phone_media_art_base64
    except ModuleNotFoundError:
      from openpilot.selfdrive.carrot.cluster.cluster_renderer import decode_phone_media_art_base64
    image = None
    try:
      image, _error = self._load_phone_media_art_image(decode_phone_media_art_base64(art), media.art_mime)
      if self._is_image_valid(image):
        side = int(L3.COVER)
        if image.width != side or image.height != side:
          rl.image_resize(image, side, side)
        self._apply_rounded_image_alpha(image, 16)
        texture = rl.load_texture_from_image(image)
        if not self._is_texture_valid(texture):
          rl.unload_texture(texture)
          texture = None
        else:
          rl.set_texture_filter(texture, rl.TextureFilter.TEXTURE_FILTER_BILINEAR)
    except Exception as exc:
      print(f"Layout 3 cover failed: {exc}")
      texture = None
    finally:
      if image is not None and self._is_image_valid(image):
        rl.unload_image(image)
    self.__dict__["_l3_cover"] = (art_hash, texture)
    return texture

  def _l3_curtain(self, state: ClusterUiState, view: L3.Layout3View) -> None:
    """Along the top of the signalled half: the red bar while signalling into an occupied blind spot (a turn signal
    is enough), else the lane change effect, only while openpilot's lane change is under way."""
    if view.collision and view.signal_side is not None:
      x0 = 0.0 if view.signal_side == "left" else L3.DESIGN_W * 0.5
      body, bar = L3.collision_bar_stops(view.pulse)
      self._l3_linear(x0, 0.0, L3.DESIGN_W * 0.5, 76.0, body, horizontal=False)
      rl.draw_rectangle_rec(rl.Rectangle(x0, 0.0, L3.DESIGN_W * 0.5, 6.0), rl.Color(*bar))
      return
    side = view.lane_side
    if side is None:
      return
    left = side == "left"
    if view.lane_effect == L3.LANE_EFFECT_SHOOTING_STAR:
      self._l3_shooting_star(view, left)
      return
    length, alpha = L3.ambient_span(view.lane_phase)
    if length < 2.0 or alpha <= 0.005:
      return
    mid = L3.DESIGN_W * 0.5
    x0 = mid - length if left else mid
    body, edge = L3.curtain_stops(L3.LANE_CHANGE, alpha)
    # while it grows, its leading tip feathers in over min(35%, 90 px); the centre end stays solid
    feather = length * min(0.35, 90.0 / length) if length < 956.0 else 0.0
    tip = x0 if left else x0 + length

    def ramp(px: float) -> float:
      if feather <= 0.0:
        return 1.0
      return max(0.0, min(1.0, abs(px - tip) / feather))

    xs = sorted({x0, x0 + length, *([tip + feather if not left else tip + feather] if left else [tip - feather])})
    xs = [px for px in xs if x0 - 1e-6 <= px <= x0 + length + 1e-6]
    ys_body = sorted({0.0, *(f * L3.CURTAIN_H for f, _ in body)})
    self._l3_grid(xs, ys_body, lambda px, py: L3.with_alpha(L3.stop_color(body, py / L3.CURTAIN_H), ramp(px)))
    self._l3_grid(xs, [0.0, 4.0], lambda px, py: L3.with_alpha(L3.stop_color(edge, py / 4.0), ramp(px)))

  def _l3_shooting_star(self, view: L3.Layout3View, left: bool) -> None:
    """The design's shooting star, kept in its half above STAR_CLIP_H: a tail along the top edge, the head's glow,
    then the sparks."""
    mid = L3.DESIGN_W * 0.5
    lo, hi = (0.0, mid) if left else (mid, L3.DESIGN_W)
    out = -1.0 if left else 1.0
    head = mid + out * view.star_travel
    color = L3.LANE_CHANGE

    tail = L3.STAR_TAIL + view.star_sweep
    stops = L3.star_tail_stops(color, tail)
    end = head - out * tail
    a, b = max(lo, min(head, end)), min(hi, max(head, end))
    if b - a > 0.5:
      xs = sorted({a, b, *(px for f, _ in stops if a < (px := head - out * f * tail) < b)})
      self._l3_grid(xs, [0.0, L3.STAR_TAIL_H],
                    lambda px, py: L3.stop_color(stops, abs(px - head) / tail))

    r = L3.STAR_HEAD_R
    a, b = max(lo, head - r), min(hi, head + r)
    if b - a > 0.5:
      head_stops = L3.star_head_stops(color)
      cy = L3.STAR_HEAD_Y
      cols = max(1, math.ceil((b - a) / 4.0))
      xs = [a + (b - a) * i / cols for i in range(cols + 1)]
      bottom = min(L3.STAR_CLIP_H, cy + r)
      rows = max(1, math.ceil(bottom / 4.0))
      ys = [bottom * j / rows for j in range(rows + 1)]
      self._l3_grid(xs, ys, lambda px, py: L3.stop_color(head_stops, math.hypot(px - head, py - cy) / r))

    for x, y, radius, life in view.sparks:
      if lo <= x <= hi and y <= L3.STAR_CLIP_H:
        rl.draw_circle_v(rl.Vector2(x, y), radius, rl.Color(*L3.rgba(color[0], color[1], color[2], life * 0.85)))
