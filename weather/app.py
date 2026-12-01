"""Adw.Application subclass: actions, shortcuts and the about dialog."""
from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gio, Gtk  # noqa: E402

from . import APP_ID, APP_NAME, VERSION
from .config import Config
from .ui import style
from .ui.window import WeatherWindow


class WeatherApplication(Adw.Application):
    def __init__(self) -> None:
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.DEFAULT_FLAGS,
        )
        self.config = Config()
        self.window: WeatherWindow | None = None

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        style.install()

        self._add_action("quit", lambda *_: self.quit(), ["<Primary>q", "<Primary>w"])

    def do_activate(self) -> None:
        if self.window is None:
            self.window = WeatherWindow(self, self.config)
            self._add_window_actions(self.window)
        self.window.present()

    # -- actions -------------------------------------------------------------

    def _add_action(self, name, callback, accels=None) -> None:
        action = Gio.SimpleAction.new(name, None)
        action.connect("activate", callback)
        self.add_action(action)
        if accels:
            self.set_accels_for_action(f"app.{name}", accels)

    def _add_window_actions(self, window) -> None:
        definitions = (
            ("refresh", lambda *_: window.refresh(force=True), ["<Primary>r", "F5"]),
            ("add-location", lambda *_: window.add_location(), ["<Primary>n"]),
            ("preferences", lambda *_: window.open_preferences(), ["<Primary>comma"]),
            ("about", lambda *_: self._show_about(window), None),
        )
        for name, callback, accels in definitions:
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            window.add_action(action)
            if accels:
                self.set_accels_for_action(f"win.{name}", accels)

    def _show_about(self, parent) -> None:
        about = Adw.AboutWindow(transient_for=parent)
        about.set_application_name(APP_NAME)
        about.set_application_icon("weather-few-clouds-symbolic")
        about.set_version(VERSION)
        about.set_developer_name("Built with Claude Code")
        about.set_license_type(Gtk.License.GPL_3_0)
        about.set_comments(
            "A weather app for the Linux desktop with no tracking of any kind.\n\n"
            "No analytics, no telemetry, no crash reporting, no advertising "
            "identifiers and no account. The only network requests are forecast "
            "and place-name lookups to open-meteo.com, and, while the Radar tab "
            "is open, radar imagery from NOAA or RainViewer."
        )
        about.add_credit_section("Weather data", ["Open-Meteo https://open-meteo.com"])
        about.add_credit_section("Radar imagery", [
            "NOAA / National Weather Service https://www.weather.gov",
            "RainViewer https://www.rainviewer.com",
        ])
        about.add_credit_section("Map data", [
            "Natural Earth https://www.naturalearthdata.com",
        ])
        about.set_website("https://open-meteo.com")
        about.present()


def main(argv=None) -> int:
    import sys

    return WeatherApplication().run(argv if argv is not None else sys.argv)
