"""The radar map: a Cairo-drawn Web Mercator view with an animated overlay.

There is no browser engine here and no map library. The land underneath is
drawn from the basemap that ships with the app, so panning and zooming cost
nothing and talk to nobody. The only thing fetched is the radar imagery
itself, and it is held in memory rather than written to disk.
"""
from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GdkPixbuf", "2.0")

from gi.repository import Adw, Gdk, GdkPixbuf, GLib, Gtk  # noqa: E402

from .. import api, geo
from ..models import Location
from . import tasks
from .style import Palette

TILE_SIZE = 256
MIN_ZOOM = 2.0
MAX_ZOOM = 11.0
DEFAULT_ZOOM = 6.6
FRAME_COUNT = 6
PLAY_INTERVAL_MS = 650
SETTLE_MS = 320          # quiet period after a pan or zoom before refetching
MAX_IMAGE_PX = 1400      # ceiling on a single WMS request
MAX_TILES = 36           # ceiling on tiles fetched for one view
TILE_WORKERS = 6         # parallel tile fetches, the same count a browser uses

ATTRIBUTION = {
    "noaa": "Radar: NOAA/NWS · Map: Natural Earth",
    "rainviewer": "Radar: RainViewer · Map: Natural Earth",
}

# dBZ-ish legend stops, light to heavy. Drawn as a compact bar, not a lie
# about precise values: both sources use their own scale.
LEGEND = (
    (0.30, 0.76, 0.40),
    (0.95, 0.90, 0.30),
    (0.93, 0.55, 0.20),
    (0.85, 0.20, 0.20),
    (0.70, 0.25, 0.75),
)


def _surface_from_png(data: bytes):
    """PNG bytes to a Cairo surface, via GdkPixbuf. Returns None on garbage."""
    try:
        loader = GdkPixbuf.PixbufLoader.new_with_type("png")
        loader.write(data)
        loader.close()
        pixbuf = loader.get_pixbuf()
    except GLib.Error:
        return None
    if pixbuf is None:
        return None
    return Gdk.Texture.new_for_pixbuf(pixbuf)


class _Overlay:
    """One fetched radar layer plus the view it was fetched for.

    Keeping the source geometry means a stale overlay can still be drawn,
    stretched into place, while its replacement is on the way. That is what
    stops the map going blank every time you drag it.
    """

    __slots__ = ("texture", "left", "top", "right", "bottom")

    def __init__(self, texture, left, top, right, bottom) -> None:
        self.texture = texture
        self.left, self.top, self.right, self.bottom = left, top, right, bottom


class RadarMap(Gtk.DrawingArea):
    """The map surface itself: basemap, radar overlay, marker and legend."""

    def __init__(self, on_view_changed) -> None:
        super().__init__()
        self._on_view_changed = on_view_changed
        self._basemap = geo.Basemap.load()
        self._centre = (0.5, 0.5)
        self._zoom = DEFAULT_ZOOM
        self._marker: Location | None = None
        self._overlays: dict = {}        # frame timestamp -> _Overlay
        self._tiles: dict = {}           # (zoom, x, y, timestamp) -> texture
        self._frame: datetime | None = None
        self._settle_source = 0

        self.set_draw_func(self._draw)
        self.set_focusable(True)
        # The first allocation lands after construction, so a view asked for
        # before then has nothing to request imagery for. A resize also
        # changes the image size we need. Both go through the same path.
        self.connect("resize", lambda *_a: self._settle())

        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._drag_begin)
        drag.connect("drag-update", self._drag_update)
        drag.connect("drag-end", lambda *_a: self._settle())
        self.add_controller(drag)

        scroll = Gtk.EventControllerScroll(
            flags=Gtk.EventControllerScrollFlags.BOTH_AXES
        )
        scroll.connect("scroll", self._scrolled)
        self.add_controller(scroll)

        Adw.StyleManager.get_default().connect(
            "notify::dark", lambda *_a: self.queue_draw()
        )

    # -- view ----------------------------------------------------------------

    @property
    def zoom(self) -> float:
        return self._zoom

    def _scale(self) -> float:
        """Pixels per unit of Mercator world space."""
        return TILE_SIZE * (2.0 ** self._zoom)

    def centre_on(self, location: Location, *, zoom: float | None = None) -> None:
        self._marker = location
        self._centre = geo.project(location.longitude, location.latitude)
        if zoom is not None:
            self._zoom = zoom
        self._settle(immediate=True)

    def view_box(self) -> tuple[float, float, float, float]:
        """Visible area as (left, top, right, bottom) in unit coordinates."""
        scale = self._scale()
        half_w = (self.get_width() or 1) / 2.0 / scale
        half_h = (self.get_height() or 1) / 2.0 / scale
        cx, cy = self._centre
        return (cx - half_w, cy - half_h, cx + half_w, cy + half_h)

    def _clamp_centre(self) -> None:
        cx, cy = self._centre
        scale = self._scale()
        half_h = (self.get_height() or 1) / 2.0 / scale
        # Longitude wraps; latitude must not run past the Mercator cutoff.
        cx = cx % 1.0
        cy = max(half_h, min(1.0 - half_h, cy)) if half_h < 0.5 else 0.5
        self._centre = (cx, cy)

    def zoom_by(self, delta: float, anchor: tuple | None = None) -> None:
        before = self._zoom
        self._zoom = max(MIN_ZOOM, min(MAX_ZOOM, self._zoom + delta))
        if self._zoom == before:
            return
        if anchor is not None:
            # Keep the point under the cursor fixed while the scale changes.
            width, height = self.get_width() or 1, self.get_height() or 1
            ax, ay = anchor
            old_scale = TILE_SIZE * (2.0 ** before)
            new_scale = self._scale()
            cx, cy = self._centre
            wx = cx + (ax - width / 2.0) / old_scale
            wy = cy + (ay - height / 2.0) / old_scale
            self._centre = (
                wx - (ax - width / 2.0) / new_scale,
                wy - (ay - height / 2.0) / new_scale,
            )
        self._clamp_centre()
        self._settle()

    def _drag_begin(self, _gesture, _x, _y) -> None:
        self._drag_origin = self._centre

    def _drag_update(self, _gesture, offset_x, offset_y) -> None:
        scale = self._scale()
        ox, oy = getattr(self, "_drag_origin", self._centre)
        self._centre = (ox - offset_x / scale, oy - offset_y / scale)
        self._clamp_centre()
        self.queue_draw()

    def _scrolled(self, _controller, _dx, dy) -> bool:
        pointer = getattr(self, "_pointer", None)
        self.zoom_by(-dy * 0.35, pointer)
        return True

    def _settle(self, *, immediate: bool = False) -> None:
        """Ask for new imagery once the view has stopped moving."""
        self.queue_draw()
        if self._settle_source:
            GLib.source_remove(self._settle_source)
            self._settle_source = 0
        if immediate:
            self._on_view_changed()
            return

        def fire():
            self._settle_source = 0
            self._on_view_changed()
            return GLib.SOURCE_REMOVE

        self._settle_source = GLib.timeout_add(SETTLE_MS, fire)

    def cancel_pending(self) -> None:
        """Drop a queued refetch, so leaving the tab does not fire one."""
        if self._settle_source:
            GLib.source_remove(self._settle_source)
            self._settle_source = 0

    # -- content -------------------------------------------------------------

    def set_frame(self, frame: datetime | None) -> None:
        self._frame = frame
        self.queue_draw()

    def put_overlay(self, frame: datetime, data: bytes, box) -> None:
        texture = _surface_from_png(data)
        if texture is not None:
            self._overlays[frame] = _Overlay(texture, *box)
            self.queue_draw()

    def put_tile(self, key, data: bytes) -> None:
        texture = _surface_from_png(data)
        if texture is not None:
            self._tiles[key] = texture
            self.queue_draw()

    def has_frame(self, frame: datetime, source: str) -> bool:
        if source == "noaa":
            return frame in self._overlays
        return any(key[3] == frame for key in self._tiles)

    def clear_imagery(self) -> None:
        self._overlays.clear()
        self._tiles.clear()
        self.queue_draw()

    # -- drawing -------------------------------------------------------------

    def _draw(self, _area, cr, width, height) -> None:
        palette = Palette()
        scale = self._scale()
        cx, cy = self._centre

        def to_screen(x: float, y: float) -> tuple[float, float]:
            return ((x - cx) * scale + width / 2.0,
                    (y - cy) * scale + height / 2.0)

        # Water, then the land outlines on top of it.
        if palette.dark:
            cr.set_source_rgb(0.08, 0.10, 0.13)
        else:
            cr.set_source_rgb(0.87, 0.90, 0.93)
        cr.paint()

        self._draw_basemap(cr, palette, to_screen, width, height)
        self._draw_radar(cr, to_screen, scale, width, height)
        self._draw_graticule(cr, palette, to_screen, width, height)
        self._draw_marker(cr, palette, to_screen)
        self._draw_legend(cr, palette, width, height)

    def _draw_basemap(self, cr, palette, to_screen, width, height) -> None:
        view = self.view_box()
        # A little slack so lines entering from off-screen still get drawn.
        pad = (view[2] - view[0]) * 0.1
        padded = (view[0] - pad, view[1] - pad, view[2] + pad, view[3] + pad)
        land = (0.16, 0.19, 0.23) if palette.dark else (0.98, 0.98, 0.97)
        cr.set_source_rgb(*land)

        for name, (line_width, alpha) in geo.LAYER_STYLE.items():
            if name == "state" and self._zoom < 4.0:
                continue
            palette.fg(cr, alpha)
            cr.set_line_width(line_width)
            cr.set_line_join(1)  # round
            for points in self._basemap.visible(name, padded):
                first = True
                for px, py in points:
                    sx, sy = to_screen(px, py)
                    if first:
                        cr.move_to(sx, sy)
                        first = False
                    else:
                        cr.line_to(sx, sy)
                cr.stroke()

    def _draw_radar(self, cr, to_screen, scale, width, height) -> None:
        frame = self._frame
        if frame is None:
            return

        overlay = self._overlays.get(frame)
        if overlay is None and self._overlays:
            # Nothing for this frame yet: show the nearest one we do have
            # rather than flashing an empty map.
            nearest = min(self._overlays, key=lambda f: abs((f - frame).total_seconds()))
            overlay = self._overlays[nearest]
        if overlay is not None:
            x0, y0 = to_screen(overlay.left, overlay.top)
            x1, y1 = to_screen(overlay.right, overlay.bottom)
            self._paint_texture(cr, overlay.texture, x0, y0, x1 - x0, y1 - y0)
            return

        for (zoom, tx, ty, stamp), texture in self._tiles.items():
            if stamp != frame:
                continue
            span = 1.0 / (2.0 ** zoom)
            sx, sy = to_screen(tx * span, ty * span)
            size = span * scale
            self._paint_texture(cr, texture, sx, sy, size, size)

    @staticmethod
    def _paint_texture(cr, texture, x, y, width, height) -> None:
        if width <= 0 or height <= 0:
            return
        snapshot = Gtk.Snapshot()
        texture.snapshot(snapshot, width, height)
        node = snapshot.to_node()
        if node is None:
            return
        cr.save()
        cr.translate(x, y)
        cr.rectangle(0, 0, width, height)
        cr.clip()
        try:
            node.draw(cr)
        except Exception:
            pass
        cr.restore()

    def _draw_graticule(self, cr, palette, to_screen, width, height) -> None:
        """Faint whole-degree lines, so distance on the map is readable."""
        if self._zoom < 5.0:
            return
        left, top, right, bottom = self.view_box()
        west, north = geo.unproject(left, top)
        east, south = geo.unproject(right, bottom)
        step = 1.0 if self._zoom < 8.0 else 0.25
        cr.set_source_rgba(*palette.grid)
        cr.set_line_width(1.0)

        start = math.floor(west / step) * step
        while start <= east:
            x, _ = to_screen(*geo.project(start, north))
            cr.move_to(round(x) + 0.5, 0)
            cr.line_to(round(x) + 0.5, height)
            start += step
        start = math.floor(south / step) * step
        while start <= north:
            _, y = to_screen(*geo.project(west, start))
            cr.move_to(0, round(y) + 0.5)
            cr.line_to(width, round(y) + 0.5)
            start += step
        cr.stroke()

    def _draw_marker(self, cr, palette, to_screen) -> None:
        if self._marker is None:
            return
        x, y = to_screen(*geo.project(self._marker.longitude, self._marker.latitude))
        cr.set_source_rgba(0, 0, 0, 0.35)
        cr.arc(x, y + 1, 6.0, 0, 2 * math.pi)
        cr.fill()
        palette.set(cr, palette.accent, 1.0)
        cr.arc(x, y, 5.0, 0, 2 * math.pi)
        cr.fill()
        cr.set_source_rgb(1, 1, 1)
        cr.set_line_width(1.8)
        cr.arc(x, y, 5.0, 0, 2 * math.pi)
        cr.stroke()

    def _draw_legend(self, cr, palette, width, height) -> None:
        bar_w, bar_h = 132.0, 7.0
        x = width - bar_w - 16.0
        y = height - bar_h - 20.0
        import cairo

        gradient = cairo.LinearGradient(x, 0, x + bar_w, 0)
        for index, colour in enumerate(LEGEND):
            gradient.add_color_stop_rgb(index / (len(LEGEND) - 1), *colour)
        cr.set_source_rgba(0, 0, 0, 0.28 if not palette.dark else 0.45)
        cr.rectangle(x - 7, y - 15, bar_w + 14, bar_h + 28)
        cr.fill()
        cr.set_source(gradient)
        cr.rectangle(x, y, bar_w, bar_h)
        cr.fill()
        cr.set_source_rgba(1, 1, 1, 0.92)
        cr.select_font_face("Cantarell")
        cr.set_font_size(9.0)
        cr.move_to(x, y - 5)
        cr.show_text("LIGHT")
        extents = cr.text_extents("HEAVY")
        cr.move_to(x + bar_w - extents.width, y - 5)
        cr.show_text("HEAVY")


class RadarView(Gtk.Box):
    """Map plus the controls around it: playback, time, zoom, attribution."""

    def __init__(self) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self._location: Location | None = None
        self._source = "noaa"
        self._frames: list[datetime] = []
        self._index = 0
        self._playing = False
        self._play_source = 0
        self._generation = 0
        self._pending = 0
        self._utc_offset = 0
        self._clock_24h = False

        self.map = RadarMap(self._view_changed)
        self.map.set_vexpand(True)
        self.map.set_hexpand(True)

        overlay = Gtk.Overlay()
        overlay.set_child(self.map)
        overlay.add_overlay(self._zoom_controls())
        overlay.add_overlay(self._status_box())
        overlay.set_vexpand(True)

        self.append(overlay)
        self.append(self._timeline())

    # -- widgets -------------------------------------------------------------

    def _zoom_controls(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_halign(Gtk.Align.END)
        box.set_valign(Gtk.Align.START)
        box.set_margin_top(12)
        box.set_margin_end(12)

        def button(icon, tooltip, callback):
            item = Gtk.Button(icon_name=icon)
            item.set_tooltip_text(tooltip)
            item.add_css_class("osd")
            item.add_css_class("circular")
            item.connect("clicked", callback)
            box.append(item)
            return item

        button("zoom-in-symbolic", "Zoom in",
               lambda *_a: self.map.zoom_by(0.8))
        button("zoom-out-symbolic", "Zoom out",
               lambda *_a: self.map.zoom_by(-0.8))
        button("find-location-symbolic", "Back to this place",
               lambda *_a: self._recentre())
        return box

    def _status_box(self) -> Gtk.Widget:
        box = Gtk.Box(spacing=8)
        box.set_halign(Gtk.Align.START)
        box.set_valign(Gtk.Align.START)
        box.set_margin_top(12)
        box.set_margin_start(12)

        self.spinner = Gtk.Spinner()
        self.status = Gtk.Label(xalign=0.0)
        self.status.add_css_class("osd")
        self.status.set_wrap(True)
        self.status.set_max_width_chars(42)
        box.append(self.spinner)
        box.append(self.status)
        self._set_status("")
        return box

    def _timeline(self) -> Gtk.Widget:
        bar = Gtk.Box(spacing=10)
        bar.set_margin_top(8)
        bar.set_margin_bottom(10)
        bar.set_margin_start(14)
        bar.set_margin_end(14)

        self.play_button = Gtk.Button(icon_name="media-playback-start-symbolic")
        self.play_button.set_tooltip_text("Play the last two hours")
        self.play_button.add_css_class("circular")
        self.play_button.connect("clicked", lambda *_a: self.toggle_play())
        bar.append(self.play_button)

        self.slider = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, 0, max(FRAME_COUNT - 1, 1), 1
        )
        self.slider.set_draw_value(False)
        self.slider.set_hexpand(True)
        self.slider.connect("value-changed", self._slider_moved)
        bar.append(self.slider)

        self.time_label = Gtk.Label(xalign=1.0)
        self.time_label.add_css_class("metric-label")
        self.time_label.set_width_chars(9)
        bar.append(self.time_label)

        self.attribution = Gtk.Label(xalign=1.0)
        self.attribution.add_css_class("attribution")
        self.attribution.add_css_class("softer")
        bar.append(self.attribution)
        return bar

    # -- state ---------------------------------------------------------------

    def show_location(self, location: Location, config) -> None:
        """Point the map at a place and load its radar."""
        same = (
            self._location is not None
            and self._location.key == location.key
        )
        self._location = location
        self._source = api.radar_source_for(location)
        self._clock_24h = bool(config.get("clock_24h"))
        self.attribution.set_text(ATTRIBUTION.get(self._source, ""))
        if not same:
            self.map.clear_imagery()
            self._frames = []
            self._index = 0
            self.map.centre_on(location, zoom=DEFAULT_ZOOM)
        else:
            self.map.centre_on(location)

    def set_utc_offset(self, seconds: int) -> None:
        self._utc_offset = int(seconds)
        self._update_time_label()

    def stop(self) -> None:
        """Go quiet: no animation, no queued refetch, no spinner.

        Called when the radar tab is left or switched off. A request already
        in flight cannot be recalled, but bumping the generation means its
        result is discarded instead of landing on a hidden widget.
        """
        self._set_playing(False)
        self.map.cancel_pending()
        self._generation += 1
        self._set_status("")

    def toggle_play(self) -> None:
        self._set_playing(not self._playing)

    def _set_playing(self, playing: bool) -> None:
        if playing == self._playing:
            return
        self._playing = playing
        if self._play_source:
            GLib.source_remove(self._play_source)
            self._play_source = 0
        if playing and len(self._frames) > 1:
            self._play_source = GLib.timeout_add(PLAY_INTERVAL_MS, self._advance)
        self.play_button.set_icon_name(
            "media-playback-pause-symbolic" if self._playing
            else "media-playback-start-symbolic"
        )

    def _advance(self) -> bool:
        if not self._frames:
            return GLib.SOURCE_CONTINUE
        self._index = (self._index + 1) % len(self._frames)
        self.slider.set_value(self._index)
        return GLib.SOURCE_CONTINUE

    def _slider_moved(self, scale) -> None:
        index = int(round(scale.get_value()))
        if not self._frames:
            return
        self._index = max(0, min(index, len(self._frames) - 1))
        self.map.set_frame(self._frames[self._index])
        self._update_time_label()

    def _update_time_label(self) -> None:
        if not self._frames:
            self.time_label.set_text("")
            return
        from datetime import timedelta
        stamp = self._frames[self._index] + timedelta(seconds=self._utc_offset)
        self.time_label.set_text(
            stamp.strftime("%H:%M") if self._clock_24h
            else stamp.strftime("%-I:%M %p").lower()
        )

    def _recentre(self) -> None:
        if self._location is not None:
            self.map.centre_on(self._location, zoom=DEFAULT_ZOOM)

    def _set_status(self, text: str, *, busy: bool = False) -> None:
        self.status.set_text(text)
        self.status.set_visible(bool(text))
        self.spinner.set_visible(busy)
        if busy:
            self.spinner.start()
        else:
            self.spinner.stop()

    # -- loading -------------------------------------------------------------

    def _view_changed(self) -> None:
        if self._location is None or self.map.get_width() <= 0:
            return
        self._generation += 1
        generation = self._generation
        if self._frames:
            self._load_imagery(generation)
        else:
            self._load_frames(generation)

    def _load_frames(self, generation: int) -> None:
        source = self._source
        self._set_status("Loading radar…", busy=True)

        def work():
            return api.radar_frames(source, FRAME_COUNT)

        def done(frames):
            if generation != self._generation:
                return
            self._frames = frames
            self._index = len(frames) - 1
            self.slider.set_range(0, max(len(frames) - 1, 1))
            self.slider.set_value(self._index)
            self.map.set_frame(frames[self._index] if frames else None)
            self._update_time_label()
            self._load_imagery(generation)

        tasks.run(work, done, lambda exc: self._failed(generation, exc))

    def _load_imagery(self, generation: int) -> None:
        if not self._frames:
            return
        if self._source == "noaa":
            self._load_wms(generation)
        else:
            self._load_tiles(generation)

    def _request_box(self):
        """The view clamped to the world, as unit coords and WMS metres."""
        left, top, right, bottom = self.map.view_box()
        left, right = max(0.0, left), min(1.0, right)
        top, bottom = max(0.0, top), min(1.0, bottom)
        if right - left <= 0 or bottom - top <= 0:
            return None
        west, north = geo.unproject(left, top)
        east, south = geo.unproject(right, bottom)
        min_x, min_y = geo.to_mercator_metres(west, south)
        max_x, max_y = geo.to_mercator_metres(east, north)
        return (left, top, right, bottom), (min_x, min_y, max_x, max_y)

    def _load_wms(self, generation: int) -> None:
        """NOAA: one composited image per frame, sized to the widget."""
        boxes = self._request_box()
        if boxes is None:
            return
        unit_box, metre_box = boxes
        width = min(int(self.map.get_width()), MAX_IMAGE_PX)
        height = min(int(self.map.get_height()), MAX_IMAGE_PX)
        if width <= 0 or height <= 0:
            return

        def fetch(frame):
            return [(frame, api.radar_image(metre_box, width, height, frame))]

        def apply(item):
            frame, data = item
            self.map.put_overlay(frame, data, unit_box)

        self._chain_frames(generation, self._frame_order(), fetch, apply)

    def _load_tiles(self, generation: int) -> None:
        """RainViewer: a grid of tiles per frame, fetched a few at a time.

        The zoom is stepped down until the grid fits inside MAX_TILES, so a
        wide window asks for coarser tiles rather than a hundred small ones.
        """
        zoom = max(0, min(10, int(round(self.map.zoom))))
        left, top, right, bottom = self.map.view_box()
        while zoom > 0:
            span = 1.0 / (2.0 ** zoom)
            across = math.ceil(right / span) - math.floor(left / span) + 1
            down = math.ceil(bottom / span) - math.floor(top / span) + 1
            if across * down <= MAX_TILES:
                break
            zoom -= 1

        span = 1.0 / (2.0 ** zoom)
        limit = 2 ** zoom
        wanted = []
        for ty in range(max(0, math.floor(top / span)),
                        min(limit, math.ceil(bottom / span) + 1)):
            for tx in range(math.floor(left / span), math.ceil(right / span) + 1):
                wanted.append((tx % limit, ty))
        if not wanted:
            return
        del wanted[MAX_TILES:]

        def fetch(frame):
            """Tiles in parallel. A tile that fails is skipped, not fatal."""
            out = []
            with ThreadPoolExecutor(max_workers=TILE_WORKERS) as pool:
                jobs = {
                    pool.submit(api.radar_tile, frame, zoom, tx, ty): (tx, ty)
                    for tx, ty in wanted
                }
                for job in jobs:
                    tx, ty = jobs[job]
                    try:
                        out.append(((zoom, tx, ty, frame), job.result()))
                    except Exception:
                        continue
            if not out:
                raise api.NetworkError("No radar tiles could be loaded.")
            return out

        def apply(item):
            key, data = item
            self.map.put_tile(key, data)

        self._chain_frames(generation, self._frame_order(), fetch, apply)

    def _chain_frames(self, generation: int, frames: list, fetch, apply) -> None:
        """Load one frame at a time, newest first, drawing each as it lands.

        Chained rather than fired all at once so the frame you are looking at
        appears in about a second instead of after the whole loop downloads.
        """
        if not frames:
            self._set_status("")
            self._resume_play()
            return
        head, tail = frames[0], frames[1:]
        if len(frames) == len(self._frames):
            self._set_status("Loading radar…", busy=True)

        def work():
            return fetch(head)

        def done(items):
            if generation != self._generation:
                return
            for item in items:
                apply(item)
            if tail:
                self._set_status("")
                self._chain_frames(generation, tail, fetch, apply)
            else:
                self._set_status("")
                self._resume_play()

        tasks.run(work, done, lambda exc: self._failed(generation, exc))

    def _frame_order(self) -> list:
        """Current frame first so something appears before the rest arrive."""
        if not self._frames:
            return []
        current = self._frames[min(self._index, len(self._frames) - 1)]
        return [current] + [f for f in self._frames if f != current]

    def _resume_play(self) -> None:
        if self._playing and not self._play_source and len(self._frames) > 1:
            self._play_source = GLib.timeout_add(PLAY_INTERVAL_MS, self._advance)

    def _failed(self, generation: int, exc: Exception) -> None:
        if generation != self._generation:
            return
        self._set_playing(False)
        self._set_status(str(exc) or "Radar is unavailable right now.")
