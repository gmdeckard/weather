"""The content panels: current conditions, hourly strip, seven-day list and
the detail metric grid.

Each panel exposes `update(report, config)` and knows nothing about where the
report came from.
"""
from __future__ import annotations

from datetime import datetime

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk  # noqa: E402

from .. import units, wmo
from .graph import COLUMN_WIDTH, HourlyGraph, RangeBar


def _heading(text: str) -> Gtk.Label:
    label = Gtk.Label(label=text, xalign=0.0)
    label.add_css_class("section-heading")
    label.add_css_class("soft")
    return label


def _card() -> Gtk.Box:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
    box.add_css_class("card-surface")
    return box


def _section(title: str, child: Gtk.Widget) -> Gtk.Box:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    header = _heading(title)
    header.set_margin_start(4)
    box.append(header)
    box.append(child)
    return box


class HeroCard(Gtk.Box):
    """Current conditions: the one thing the user came to see."""

    def __init__(self) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add_css_class("card-surface")

        outer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=18)
        outer.set_margin_top(26)
        outer.set_margin_bottom(26)
        outer.set_margin_start(26)
        outer.set_margin_end(26)

        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        left.set_hexpand(True)
        left.set_valign(Gtk.Align.CENTER)

        self.temperature = Gtk.Label(label="--°", xalign=0.0)
        self.temperature.add_css_class("hero-temperature")
        left.append(self.temperature)

        self.condition = Gtk.Label(label="", xalign=0.0)
        self.condition.add_css_class("hero-condition")
        left.append(self.condition)

        self.feels = Gtk.Label(label="", xalign=0.0)
        self.feels.add_css_class("hero-feels")
        self.feels.add_css_class("soft")
        self.feels.set_margin_top(4)
        left.append(self.feels)

        outer.append(left)

        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        right.set_valign(Gtk.Align.CENTER)
        right.set_halign(Gtk.Align.END)

        self.icon = Gtk.Image()
        self.icon.set_pixel_size(96)
        self.icon.add_css_class("soft")
        right.append(self.icon)

        self.range = Gtk.Label(label="")
        self.range.add_css_class("hero-range")
        self.range.add_css_class("soft")
        right.append(self.range)

        outer.append(right)
        self.append(outer)

    def update(self, report, config) -> None:
        unit = config.get("temperature_unit")
        current = report.current

        self.temperature.set_label(units.temperature_text(current.temperature_c, unit))
        self.condition.set_label(wmo.label(current.weather_code))
        self.icon.set_from_icon_name(
            wmo.icon_name(current.weather_code, current.is_day)
        )

        feels = units.temperature_text(current.apparent_c, unit)
        delta = abs(current.apparent_c - current.temperature_c)
        if delta < 0.6:
            self.feels.set_label("Feels about the same")
        else:
            self.feels.set_label(f"Feels like {feels}")

        if report.daily:
            today = report.daily[0]
            high = units.temperature_text(today.high_c, unit)
            low = units.temperature_text(today.low_c, unit)
            self.range.set_label(f"H {high}   L {low}")
        else:
            self.range.set_label("")


class HourlySection(Gtk.Box):
    """48 hours of temperature, scrollable sideways."""

    def __init__(self) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10)

        header = _heading("Hourly forecast")
        header.set_margin_start(4)
        self.append(header)

        card = _card()
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        scroller.set_propagate_natural_height(True)
        scroller.set_margin_top(8)
        scroller.set_margin_bottom(8)

        self.graph = HourlyGraph()
        scroller.set_child(self.graph)
        card.append(scroller)
        self.append(card)

    def update(self, report, config) -> None:
        now = datetime.now()
        upcoming = [h for h in report.hourly if h.time >= now.replace(minute=0, second=0, microsecond=0)]
        if not upcoming:
            upcoming = report.hourly
        self.graph.set_hours(
            upcoming,
            config.get("temperature_unit"),
            bool(config.get("clock_24h")),
        )


class DailyRow(Gtk.Box):
    def __init__(self) -> None:
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        self.set_margin_top(10)
        self.set_margin_bottom(10)
        self.set_margin_start(18)
        self.set_margin_end(18)

        self.name = Gtk.Label(xalign=0.0)
        self.name.add_css_class("day-name")
        self.name.set_size_request(92, -1)
        self.append(self.name)

        self.icon = Gtk.Image()
        self.icon.set_pixel_size(22)
        self.icon.add_css_class("soft")
        self.append(self.icon)

        self.precipitation = Gtk.Label(xalign=0.0)
        self.precipitation.add_css_class("soft")
        self.precipitation.set_size_request(48, -1)
        self.append(self.precipitation)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        self.append(spacer)

        self.low = Gtk.Label(xalign=1.0)
        self.low.add_css_class("soft")
        self.low.set_size_request(40, -1)
        self.append(self.low)

        self.bar = RangeBar()
        self.append(self.bar)

        self.high = Gtk.Label(xalign=1.0)
        self.high.set_size_request(40, -1)
        self.append(self.high)

    def update(self, day, index, week_low, week_high, config, current_c=None) -> None:
        unit = config.get("temperature_unit")

        if index == 0:
            self.name.set_label("Today")
        elif index == 1:
            self.name.set_label("Tomorrow")
        else:
            self.name.set_label(day.date.strftime("%A"))

        self.icon.set_from_icon_name(wmo.icon_name(day.weather_code, True))
        self.icon.set_tooltip_text(wmo.label(day.weather_code))

        if day.precipitation_probability >= 10:
            self.precipitation.set_label(f"{day.precipitation_probability:.0f}%")
        else:
            self.precipitation.set_label("")

        self.low.set_label(units.temperature_text(day.low_c, unit))
        self.high.set_label(units.temperature_text(day.high_c, unit))

        self.bar.set_range(
            units.temperature(day.low_c, unit),
            units.temperature(day.high_c, unit),
            units.temperature(week_low, unit),
            units.temperature(week_high, unit),
            units.temperature(current_c, unit) if current_c is not None else None,
        )


class DailySection(Gtk.Box):
    def __init__(self) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10)

        header = _heading("7-day forecast")
        header.set_margin_start(4)
        self.append(header)

        self._card = _card()
        self._rows: list[DailyRow] = []
        self._separators: list[Gtk.Widget] = []
        self.append(self._card)

    def update(self, report, config) -> None:
        days = report.daily[:7]
        while len(self._rows) < len(days):
            if self._rows:
                separator = Gtk.Separator()
                separator.add_css_class("softer")
                self._card.append(separator)
                self._separators.append(separator)
            row = DailyRow()
            self._card.append(row)
            self._rows.append(row)

        for index, row in enumerate(self._rows):
            visible = index < len(days)
            row.set_visible(visible)
            if index > 0 and index - 1 < len(self._separators):
                self._separators[index - 1].set_visible(visible)

        if not days:
            return

        week_low = min(d.low_c for d in days)
        week_high = max(d.high_c for d in days)

        for index, day in enumerate(days):
            current = report.current.temperature_c if index == 0 else None
            self._rows[index].update(
                day, index, week_low, week_high, config, current
            )


class Metric(Gtk.Box):
    def __init__(self, label: str, icon: str) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.set_margin_top(16)
        self.set_margin_bottom(16)
        self.set_margin_start(18)
        self.set_margin_end(18)
        self.set_hexpand(True)

        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        image = Gtk.Image.new_from_icon_name(icon)
        image.set_pixel_size(13)
        image.add_css_class("soft")
        head.append(image)
        caption = Gtk.Label(label=label, xalign=0.0)
        caption.add_css_class("metric-label")
        caption.add_css_class("soft")
        head.append(caption)
        self.append(head)

        self.value = Gtk.Label(label="--", xalign=0.0)
        self.value.add_css_class("metric-value")
        self.append(self.value)

    def set_value(self, text: str) -> None:
        self.value.set_label(text)


class DetailsSection(Gtk.Box):
    def __init__(self) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10)

        header = _heading("Details")
        header.set_margin_start(4)
        self.append(header)

        card = _card()
        self.grid = Gtk.FlowBox()
        self.grid.set_selection_mode(Gtk.SelectionMode.NONE)
        self.grid.set_homogeneous(True)
        self.grid.set_min_children_per_line(2)
        self.grid.set_max_children_per_line(4)
        self.grid.set_row_spacing(0)
        self.grid.set_column_spacing(0)

        self.metrics = {
            "humidity": Metric("Humidity", "weather-showers-scattered-symbolic"),
            "wind": Metric("Wind", "weather-windy-symbolic"),
            "gust": Metric("Gusts", "weather-windy-symbolic"),
            "pressure": Metric("Pressure", "weather-clear-symbolic"),
            "precipitation": Metric("Precipitation", "weather-showers-symbolic"),
            "cloud": Metric("Cloud cover", "weather-overcast-symbolic"),
            "sunrise": Metric("Sunrise", "daytime-sunrise-symbolic"),
            "sunset": Metric("Sunset", "daytime-sunset-symbolic"),
            "uv": Metric("UV index", "weather-clear-symbolic"),
        }
        for metric in self.metrics.values():
            self.grid.append(metric)

        card.append(self.grid)
        self.append(card)

    def update(self, report, config) -> None:
        current = report.current
        wind_unit = config.get("wind_unit")
        clock_24h = bool(config.get("clock_24h"))

        self.metrics["humidity"].set_value(f"{current.humidity:.0f}%")
        self.metrics["wind"].set_value(
            f"{units.wind_text(current.wind_kmh, wind_unit)} "
            f"{units.bearing_text(current.wind_direction)}"
        )
        self.metrics["gust"].set_value(
            units.wind_text(current.wind_gust_kmh, wind_unit)
        )
        self.metrics["pressure"].set_value(
            units.pressure_text(current.pressure_hpa, config.get("pressure_unit"))
        )
        self.metrics["precipitation"].set_value(
            units.precipitation_text(
                current.precipitation_mm, config.get("precipitation_unit")
            )
        )
        self.metrics["cloud"].set_value(f"{current.cloud_cover:.0f}%")

        today = report.daily[0] if report.daily else None
        if today and today.sunrise:
            self.metrics["sunrise"].set_value(units.clock_text(today.sunrise, clock_24h))
        else:
            self.metrics["sunrise"].set_value("--")
        if today and today.sunset:
            self.metrics["sunset"].set_value(units.clock_text(today.sunset, clock_24h))
        else:
            self.metrics["sunset"].set_value("--")
        if today:
            self.metrics["uv"].set_value(units.uv_text(today.uv_index_max))
        else:
            self.metrics["uv"].set_value("--")
