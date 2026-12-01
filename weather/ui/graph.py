"""Cairo-drawn chart widgets: the hourly temperature curve and the
seven-day temperature range bars.

These are the two places the app earns its look, so they are drawn by hand
against the Adwaita palette rather than pulled from a charting library.
"""
from __future__ import annotations

import math

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk  # noqa: E402

from .. import units, wmo
from .style import Palette

COLUMN_WIDTH = 62
GRAPH_HEIGHT = 196

# Vertical bands inside the hourly graph. Everything below the curve is a
# stack with real gaps between the rows, measured against CURVE_BOTTOM, so
# no two of them can land on each other:
#
#   116  CURVE_BOTTOM .... axis the curve and the precipitation bars sit on
#   132  PRECIP_TEXT_Y ... baseline of the "40%" labels
#   142  ICON_Y .......... top of the 18px symbolic icon (142-160)
#   178  HOUR_Y .......... baseline of the hour labels
PAD_TOP = 26          # temperature labels
CURVE_TOP = 34
CURVE_HEIGHT = 82
CURVE_BOTTOM = CURVE_TOP + CURVE_HEIGHT
PRECIP_TEXT_Y = 132
ICON_SIZE = 18
ICON_Y = 142
HOUR_Y = 178


def _rounded_rect(cr, x, y, width, height, radius) -> None:
    radius = min(radius, height / 2.0, width / 2.0)
    cr.new_sub_path()
    cr.arc(x + width - radius, y + radius, radius, -math.pi / 2, 0)
    cr.arc(x + width - radius, y + height - radius, radius, 0, math.pi / 2)
    cr.arc(x + radius, y + height - radius, radius, math.pi / 2, math.pi)
    cr.arc(x + radius, y + radius, radius, math.pi, 3 * math.pi / 2)
    cr.close_path()


def _catmull_rom(cr, points) -> None:
    """Stroke a smooth curve through `points` using Catmull-Rom segments."""
    if len(points) < 2:
        return
    cr.move_to(*points[0])
    for i in range(len(points) - 1):
        p0 = points[i - 1] if i > 0 else points[i]
        p1 = points[i]
        p2 = points[i + 1]
        p3 = points[i + 2] if i + 2 < len(points) else points[i + 1]
        cr.curve_to(
            p1[0] + (p2[0] - p0[0]) / 6.0,
            p1[1] + (p2[1] - p0[1]) / 6.0,
            p2[0] - (p3[0] - p1[0]) / 6.0,
            p2[1] - (p3[1] - p1[1]) / 6.0,
            p2[0],
            p2[1],
        )


class HourlyGraph(Gtk.DrawingArea):
    """A horizontally scrolling 48-hour temperature curve."""

    def __init__(self) -> None:
        super().__init__()
        self._hours = []
        self._temperature_unit = "fahrenheit"
        self._clock_24h = True
        self.set_content_height(GRAPH_HEIGHT)
        self.set_draw_func(self._draw)
        Adw.StyleManager.get_default().connect(
            "notify::dark", lambda *_: self.queue_draw()
        )

    def set_hours(self, hours, temperature_unit: str, clock_24h: bool) -> None:
        self._hours = list(hours)[:48]
        self._temperature_unit = temperature_unit
        self._clock_24h = clock_24h
        self.set_content_width(max(len(self._hours), 1) * COLUMN_WIDTH)
        self.queue_draw()

    # -- drawing -------------------------------------------------------------

    def _draw(self, area, cr, width, height) -> None:
        hours = self._hours
        if len(hours) < 2:
            return

        palette = Palette()
        unit = self._temperature_unit

        temperatures = [units.temperature(h.temperature_c, unit) for h in hours]
        low, high = min(temperatures), max(temperatures)
        span = max(high - low, 1.0)

        def x_for(index: int) -> float:
            return index * COLUMN_WIDTH + COLUMN_WIDTH / 2.0

        def y_for(value: float) -> float:
            return CURVE_BOTTOM - ((value - low) / span) * CURVE_HEIGHT

        points = [(x_for(i), y_for(t)) for i, t in enumerate(temperatures)]

        # Baseline under the curve area.
        cr.set_source_rgba(*palette.grid)
        cr.set_line_width(1.0)
        cr.move_to(0, CURVE_BOTTOM + 0.5)
        cr.line_to(width, CURVE_BOTTOM + 0.5)
        cr.stroke()

        # Precipitation probability as soft columns behind everything.
        for index, hour in enumerate(hours):
            probability = max(0.0, min(100.0, hour.precipitation_probability))
            if probability < 5:
                continue
            bar_height = (probability / 100.0) * 34.0
            x = index * COLUMN_WIDTH + COLUMN_WIDTH * 0.28
            bar_width = COLUMN_WIDTH * 0.44
            palette.set(cr, palette.accent, 0.16)
            _rounded_rect(
                cr, x, CURVE_BOTTOM - bar_height, bar_width, bar_height, 3
            )
            cr.fill()

        # Gradient fill below the temperature curve.
        import cairo

        gradient = cairo.LinearGradient(0, CURVE_TOP - 6, 0, CURVE_BOTTOM)
        r, g, b = palette.accent
        gradient.add_color_stop_rgba(0.0, r, g, b, 0.28)
        gradient.add_color_stop_rgba(1.0, r, g, b, 0.0)

        cr.save()
        _catmull_rom(cr, points)
        cr.line_to(points[-1][0], CURVE_BOTTOM)
        cr.line_to(points[0][0], CURVE_BOTTOM)
        cr.close_path()
        cr.set_source(gradient)
        cr.fill()
        cr.restore()

        # The curve itself.
        cr.set_line_width(2.4)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        palette.set(cr, palette.accent, 0.95)
        _catmull_rom(cr, points)
        cr.stroke()

        # "Now" marker on the first column.
        palette.set(cr, palette.accent, 1.0)
        cr.arc(points[0][0], points[0][1], 4.0, 0, 2 * math.pi)
        cr.fill()
        palette.fg(cr, 0.0)

        # Per-hour labels, icons and temperature readings.
        for index, hour in enumerate(hours):
            centre = x_for(index)

            # Temperature above the curve.
            palette.fg(cr, 0.85)
            cr.select_font_face("Cantarell", cairo.FONT_SLANT_NORMAL,
                                cairo.FONT_WEIGHT_NORMAL)
            cr.set_font_size(12.0)
            text = units.temperature_text(hour.temperature_c, unit)
            extents = cr.text_extents(text)
            cr.move_to(centre - extents.width / 2.0, points[index][1] - 11)
            cr.show_text(text)

            # Precipitation percentage, only when it is worth saying.
            probability = hour.precipitation_probability
            if probability >= 20:
                palette.set(cr, palette.accent, 0.85)
                cr.set_font_size(10.0)
                text = f"{probability:.0f}%"
                extents = cr.text_extents(text)
                cr.move_to(centre - extents.width / 2.0, PRECIP_TEXT_Y)
                cr.show_text(text)

            # Hour label.
            palette.fg(cr, 0.95 if index == 0 else 0.5)
            cr.select_font_face(
                "Cantarell",
                cairo.FONT_SLANT_NORMAL,
                cairo.FONT_WEIGHT_BOLD if index == 0 else cairo.FONT_WEIGHT_NORMAL,
            )
            cr.set_font_size(11.0)
            text = "Now" if index == 0 else units.hour_text(hour.time, self._clock_24h)
            extents = cr.text_extents(text)
            cr.move_to(centre - extents.width / 2.0, HOUR_Y)
            cr.show_text(text)

            # Midnight divider helps read across days.
            if index > 0 and hour.time.hour == 0:
                cr.set_source_rgba(*palette.grid)
                cr.set_line_width(1.0)
                cr.move_to(index * COLUMN_WIDTH + 0.5, CURVE_TOP - 20)
                cr.line_to(index * COLUMN_WIDTH + 0.5, CURVE_BOTTOM + 4)
                cr.stroke()

        # Icons are real symbolic icons, rendered through the icon theme.
        self._draw_icons(cr, hours, palette)

    def _draw_icons(self, cr, hours, palette) -> None:
        theme = Gtk.IconTheme.get_for_display(self.get_display())
        scale = self.get_scale_factor()
        for index, hour in enumerate(hours):
            name = wmo.icon_name(hour.weather_code, hour.is_day)
            paintable = theme.lookup_icon(
                name, None, ICON_SIZE, scale, Gtk.TextDirection.NONE,
                Gtk.IconLookupFlags.FORCE_SYMBOLIC,
            )
            if paintable is None:
                continue
            snapshot = Gtk.Snapshot()
            paintable.snapshot(snapshot, ICON_SIZE, ICON_SIZE)
            node = snapshot.to_node()
            if node is None:
                continue
            cr.save()
            cr.translate(
                index * COLUMN_WIDTH + (COLUMN_WIDTH - ICON_SIZE) / 2.0, ICON_Y
            )
            palette.fg(cr, 0.75)
            try:
                node.draw(cr)
            except Exception:
                pass
            cr.restore()


class RangeBar(Gtk.DrawingArea):
    """One day's high/low shown as a segment of the whole week's range."""

    def __init__(self) -> None:
        super().__init__()
        self._low = 0.0
        self._high = 0.0
        self._week_low = 0.0
        self._week_high = 1.0
        self._now = None
        self.set_content_width(132)
        self.set_content_height(8)
        self.set_valign(Gtk.Align.CENTER)
        self.set_draw_func(self._draw)
        Adw.StyleManager.get_default().connect(
            "notify::dark", lambda *_: self.queue_draw()
        )

    def set_range(self, low, high, week_low, week_high, now=None) -> None:
        self._low, self._high = low, high
        self._week_low, self._week_high = week_low, week_high
        self._now = now
        self.queue_draw()

    def _draw(self, area, cr, width, height) -> None:
        palette = Palette()
        span = max(self._week_high - self._week_low, 1.0)
        radius = height / 2.0

        # Track.
        cr.set_source_rgba(*palette.grid)
        _rounded_rect(cr, 0, 0, width, height, radius)
        cr.fill()

        start = (self._low - self._week_low) / span
        end = (self._high - self._week_low) / span
        x0 = start * width
        segment_width = max((end - start) * width, height)
        if x0 + segment_width > width:
            x0 = width - segment_width

        import cairo

        gradient = cairo.LinearGradient(0, 0, width, 0)
        for stop in (0.0, 0.5, 1.0):
            colour = palette.temperature_colour(stop)
            gradient.add_color_stop_rgb(stop, *colour)

        cr.save()
        _rounded_rect(cr, x0, 0, segment_width, height, radius)
        cr.clip()
        cr.set_source(gradient)
        cr.paint()
        cr.restore()

        # Today's current reading, marked on the bar.
        if self._now is not None and self._high > self._low:
            position = (self._now - self._week_low) / span
            x = max(radius, min(width - radius, position * width))
            cr.set_source_rgb(1, 1, 1)
            cr.arc(x, height / 2.0, radius - 1.0, 0, 2 * math.pi)
            cr.fill_preserve()
            palette.fg(cr, 0.35)
            cr.set_line_width(1.0)
            cr.stroke()
