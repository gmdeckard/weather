"""Preferences window: units, clock, refresh, and a plain-language account of
exactly what the app sends and stores.
"""
from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk  # noqa: E402

from .. import api, config as config_module

TEMPERATURE_OPTIONS = [("celsius", "Celsius (°C)"), ("fahrenheit", "Fahrenheit (°F)")]
WIND_OPTIONS = [
    ("kmh", "Kilometres per hour"),
    ("mph", "Miles per hour"),
    ("ms", "Metres per second"),
    ("kn", "Knots"),
]
PRESSURE_OPTIONS = [
    ("hpa", "Hectopascals (hPa)"),
    ("inhg", "Inches of mercury (inHg)"),
    ("mmhg", "Millimetres of mercury (mmHg)"),
]
PRECIPITATION_OPTIONS = [("mm", "Millimetres"), ("inch", "Inches")]


class PreferencesWindow(Adw.PreferencesWindow):
    def __init__(self, parent, config, on_change) -> None:
        super().__init__(transient_for=parent, modal=True)
        self.set_title("Preferences")
        self.set_default_size(540, 640)
        self._config = config
        self._on_change = on_change

        self.add(self._units_page())
        self.add(self._general_page())
        self.add(self._privacy_page())

    # -- helpers -------------------------------------------------------------

    def _combo(self, title, key, options):
        row = Adw.ComboRow()
        row.set_title(title)
        model = Gtk.StringList()
        for _value, label in options:
            model.append(label)
        row.set_model(model)

        current = self._config.get(key)
        values = [value for value, _label in options]
        row.set_selected(values.index(current) if current in values else 0)

        def changed(combo, _param):
            self._config.set(key, values[combo.get_selected()])
            self._on_change()

        row.connect("notify::selected", changed)
        return row

    # -- pages ---------------------------------------------------------------

    def _units_page(self):
        page = Adw.PreferencesPage()
        page.set_title("Units")
        page.set_icon_name("accessories-calculator-symbolic")

        group = Adw.PreferencesGroup()
        group.set_title("Measurement")
        group.set_description(
            "Changing units never triggers a new download — readings are "
            "stored in metric and converted on screen."
        )
        group.add(self._combo("Temperature", "temperature_unit", TEMPERATURE_OPTIONS))
        group.add(self._combo("Wind speed", "wind_unit", WIND_OPTIONS))
        group.add(self._combo("Pressure", "pressure_unit", PRESSURE_OPTIONS))
        group.add(self._combo("Precipitation", "precipitation_unit", PRECIPITATION_OPTIONS))
        page.add(group)
        return page

    def _general_page(self):
        page = Adw.PreferencesPage()
        page.set_title("General")
        page.set_icon_name("preferences-system-symbolic")

        group = Adw.PreferencesGroup()
        group.set_title("Display")

        clock = Adw.SwitchRow()
        clock.set_title("24-hour clock")
        clock.set_active(bool(self._config.get("clock_24h")))

        def clock_changed(row, _param):
            self._config.set("clock_24h", row.get_active())
            self._on_change()

        clock.connect("notify::active", clock_changed)
        group.add(clock)

        radar = Adw.SwitchRow()
        radar.set_title("Show the radar tab")
        radar.set_subtitle(
            "Radar imagery comes from a different provider than the forecast. "
            "Turn this off and no request is ever made to one."
        )
        radar.set_subtitle_lines(0)
        radar.set_active(bool(self._config.get("radar_enabled", True)))

        def radar_changed(row, _param):
            self._config.set("radar_enabled", row.get_active())
            self._on_change()

        radar.connect("notify::active", radar_changed)
        group.add(radar)
        page.add(group)

        refresh_group = Adw.PreferencesGroup()
        refresh_group.set_title("Updates")
        refresh_group.set_description(
            "Automatic refresh only runs while the window is open."
        )

        refresh = Adw.SpinRow.new_with_range(0, 180, 5)
        refresh.set_title("Refresh interval")
        refresh.set_subtitle("Minutes between updates — 0 to refresh manually only")
        refresh.set_value(float(self._config.get("auto_refresh_minutes") or 0))

        def refresh_changed(row, _param):
            self._config.set("auto_refresh_minutes", int(row.get_value()))
            self._on_change()

        refresh.connect("notify::value", refresh_changed)
        refresh_group.add(refresh)
        page.add(refresh_group)
        return page

    def _privacy_page(self):
        page = Adw.PreferencesPage()
        page.set_title("Privacy")
        page.set_icon_name("channel-secure-symbolic")

        sent = Adw.PreferencesGroup()
        sent.set_title("What leaves this computer")
        sent.set_description(
            "Three hosts, all over HTTPS, none of which needs an account or "
            "an API key. There is no analytics, telemetry, crash reporting, "
            "advertising or account system anywhere in this application."
        )

        for title, subtitle in (
            ("Forecast requests",
             "A latitude and longitude rounded to 3 decimal places (~100 m) "
             "and the list of weather variables requested."),
            ("Place searches",
             "Only the text you type into the search field."),
            ("Radar imagery",
             "Only while the Radar tab is open: the map area you are looking "
             "at, sent to NOAA inside the United States or to RainViewer "
             "elsewhere. The coastlines and borders are drawn from a file "
             "that ships with the app, so panning the map fetches nothing."),
            ("Never sent",
             "No cookies, no referrer, no device or install identifier, "
             "no account, no IP-based location lookup. The User-Agent string "
             "is a fixed, generic value."),
        ):
            row = Adw.ActionRow()
            row.set_title(title)
            row.set_subtitle(subtitle)
            row.set_subtitle_lines(0)
            sent.add(row)
        page.add(sent)

        stored = Adw.PreferencesGroup()
        stored.set_title("What is stored locally")

        config_row = Adw.ActionRow()
        config_row.set_title("Settings and saved places")
        config_row.set_subtitle(str(config_module.CONFIG_FILE))
        config_row.set_subtitle_lines(0)
        stored.add(config_row)

        cache_row = Adw.ActionRow()
        cache_row.set_title("Last forecast per place")
        cache_row.set_subtitle(
            f"{config_module.CACHE_DIR} — lets the app show readings while "
            "offline. Radar imagery is never written here; it is held in "
            "memory and discarded when the app closes."
        )
        cache_row.set_subtitle_lines(0)

        clear = Gtk.Button(label="Clear")
        clear.set_valign(Gtk.Align.CENTER)
        clear.add_css_class("destructive-action")

        def clear_cache(button):
            removed = api.clear_cache()
            api.forget_radar()
            button.set_label("Cleared" if removed else "Empty")
            button.set_sensitive(False)

        clear.connect("clicked", clear_cache)
        cache_row.add_suffix(clear)
        stored.add(cache_row)
        page.add(stored)

        source = Adw.PreferencesGroup()
        source.set_title("Data sources")
        for title, subtitle in (
            ("Open-Meteo",
             "Forecasts and place-name search. Free open data, no API key or "
             "account required. Licensed CC BY 4.0."),
            ("NOAA / National Weather Service",
             "Radar inside the United States. A public government service, "
             "no key required."),
            ("RainViewer",
             "Radar outside the United States. Free public tiles, no key "
             "required."),
            ("Natural Earth",
             "The coastlines, borders and state lines drawn under the radar. "
             "Public domain, bundled with the app, never fetched."),
        ):
            row = Adw.ActionRow()
            row.set_title(title)
            row.set_subtitle(subtitle)
            row.set_subtitle_lines(0)
            source.add(row)
        page.add(source)
        return page
