"""Main application window."""
from __future__ import annotations

import time
from datetime import datetime

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, Gtk  # noqa: E402

from .. import api, units
from ..models import Location
from . import tasks
from .cards import DailySection, DetailsSection, HeroCard, HourlySection
from .preferences import PreferencesWindow
from .radar import RadarView
from .search import LocationSearchWindow

STALE_AFTER_SECONDS = 2 * 60 * 60


class WeatherWindow(Adw.ApplicationWindow):
    def __init__(self, application, config) -> None:
        super().__init__(application=application)
        self._config = config
        self._generation = 0
        self._refresh_source = 0
        self._row_locations: list[Location] = []

        geometry = config.get("window") or {}
        self.set_default_size(
            int(geometry.get("width", 1000)), int(geometry.get("height", 760))
        )
        if geometry.get("maximized"):
            self.maximize()

        self.set_title("Weather")
        self._build()
        self.connect("close-request", self._on_close)

        self._reload_sidebar()
        self._schedule_auto_refresh()
        self.refresh()

    # -- construction --------------------------------------------------------

    def _build(self) -> None:
        self.split = Adw.NavigationSplitView()
        self.split.set_min_sidebar_width(260)
        self.split.set_max_sidebar_width(320)
        self.split.set_sidebar(self._build_sidebar())
        self.split.set_content(self._build_content())

        breakpoint_bin = Adw.BreakpointBin()
        breakpoint_bin.set_size_request(360, 320)
        breakpoint_bin.set_child(self.split)

        condition = Adw.BreakpointCondition.parse("max-width: 680px")
        narrow = Adw.Breakpoint.new(condition)
        narrow.add_setter(self.split, "collapsed", True)
        breakpoint_bin.add_breakpoint(narrow)

        self.set_content(breakpoint_bin)

    def _build_sidebar(self) -> Adw.NavigationPage:
        view = Adw.ToolbarView()

        header = Adw.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title="Places", subtitle=""))

        add = Gtk.Button.new_from_icon_name("list-add-symbolic")
        add.set_tooltip_text("Add a place (Ctrl+N)")
        add.connect("clicked", lambda *_: self.add_location())
        header.pack_start(add)

        menu = Gtk.MenuButton()
        menu.set_icon_name("open-menu-symbolic")
        menu.set_tooltip_text("Main menu")
        menu.set_menu_model(self._main_menu())
        header.pack_end(menu)

        view.add_top_bar(header)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_vexpand(True)

        self.places = Gtk.ListBox()
        self.places.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.places.add_css_class("navigation-sidebar")
        self.places.connect("row-selected", self._on_place_selected)
        scroller.set_child(self.places)

        self.sidebar_stack = Gtk.Stack()
        self.sidebar_stack.add_named(scroller, "list")

        empty = Adw.StatusPage()
        empty.set_icon_name("find-location-symbolic")
        empty.set_title("No places yet")
        self.sidebar_stack.add_named(empty, "empty")
        self.sidebar_stack.set_visible_child_name("list")

        view.set_content(self.sidebar_stack)
        return Adw.NavigationPage(child=view, title="Places")

    def _main_menu(self) -> "Gio.Menu":
        from gi.repository import Gio

        menu = Gio.Menu()
        section = Gio.Menu()
        section.append("Refresh", "win.refresh")
        section.append("Add Place…", "win.add-location")
        menu.append_section(None, section)

        tail = Gio.Menu()
        tail.append("Preferences", "win.preferences")
        tail.append("About Weather", "win.about")
        menu.append_section(None, tail)
        return menu

    def _build_content(self) -> Adw.NavigationPage:
        view = Adw.ToolbarView()

        header = Adw.HeaderBar()
        self.title_widget = Adw.WindowTitle(title="Weather", subtitle="")
        header.set_title_widget(self.title_widget)

        self.refresh_button = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        self.refresh_button.set_tooltip_text("Refresh (Ctrl+R)")
        self.refresh_button.connect("clicked", lambda *_: self.refresh(force=True))
        header.pack_end(self.refresh_button)

        self.spinner = Gtk.Spinner()
        self.spinner.set_visible(False)
        header.pack_end(self.spinner)

        view.add_top_bar(header)

        self.banner = Adw.Banner()
        self.banner.set_revealed(False)
        self.banner.set_button_label("Retry")
        self.banner.connect("button-clicked", lambda *_: self.refresh(force=True))

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_vexpand(True)

        # Empty state, shown on first run.
        welcome = Adw.StatusPage()
        welcome.set_icon_name("weather-few-clouds-symbolic")
        welcome.set_title("Add a place to begin")
        welcome.set_description(
            "Search for a city to see its forecast. No location is detected "
            "automatically and nothing is tracked."
        )
        welcome_button = Gtk.Button(label="Add a Place")
        welcome_button.add_css_class("suggested-action")
        welcome_button.add_css_class("pill")
        welcome_button.set_halign(Gtk.Align.CENTER)
        welcome_button.connect("clicked", lambda *_: self.add_location())
        welcome.set_child(welcome_button)
        self.stack.add_named(welcome, "welcome")

        loading = Adw.StatusPage()
        loading_spinner = Gtk.Spinner()
        loading_spinner.set_size_request(42, 42)
        loading_spinner.start()
        loading.set_child(loading_spinner)
        loading.set_title("Loading forecast")
        self.stack.add_named(loading, "loading")

        self.error_page = Adw.StatusPage()
        self.error_page.set_icon_name("network-offline-symbolic")
        self.error_page.set_title("Could not load the forecast")
        retry = Gtk.Button(label="Try Again")
        retry.add_css_class("suggested-action")
        retry.add_css_class("pill")
        retry.set_halign(Gtk.Align.CENTER)
        retry.connect("clicked", lambda *_: self.refresh(force=True))
        self.error_page.set_child(retry)
        self.stack.add_named(self.error_page, "error")

        self.stack.add_named(self._build_main_view(), "forecast")
        self.stack.set_visible_child_name("welcome")

        wrapper = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        wrapper.append(self.banner)
        wrapper.append(self.stack)
        view.set_content(wrapper)

        # Tabs along the bottom rather than in the header, so the place name
        # stays visible while you switch between the forecast and the map.
        self.view_switcher = Adw.ViewSwitcherBar()
        self.view_switcher.set_stack(self.view_stack)
        self.view_switcher.set_reveal(True)
        view.add_bottom_bar(self.view_switcher)

        return Adw.NavigationPage(child=view, title="Forecast")

    def _build_main_view(self) -> Gtk.Widget:
        """Forecast and radar as two pages of one switcher."""
        self.view_stack = Adw.ViewStack()
        self.view_stack.set_vexpand(True)

        self.view_stack.add_titled_with_icon(
            self._build_forecast_view(), "forecast", "Forecast",
            "weather-few-clouds-symbolic",
        )

        self.radar = RadarView()
        self.radar_page = self.view_stack.add_titled_with_icon(
            self.radar, "radar", "Radar", "find-location-symbolic",
        )
        self.radar_page.set_visible(bool(self._config.get("radar_enabled", True)))

        self.view_stack.connect(
            "notify::visible-child-name", lambda *_a: self._view_page_changed()
        )
        return self.view_stack

    def _view_page_changed(self) -> None:
        """Radar only reaches the network once you actually open the tab."""
        showing_radar = self.view_stack.get_visible_child_name() == "radar"
        if showing_radar:
            location = self._current_location
            if location is not None:
                self.radar.show_location(location, self._config)
        else:
            self.radar.stop()

    def apply_radar_setting(self) -> None:
        """Show or hide the radar tab after the preference changes."""
        enabled = bool(self._config.get("radar_enabled", True))
        self.radar_page.set_visible(enabled)
        if not enabled:
            self.radar.stop()
            if self.view_stack.get_visible_child_name() == "radar":
                self.view_stack.set_visible_child_name("forecast")

    def _build_forecast_view(self) -> Gtk.Widget:
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        clamp = Adw.Clamp()
        clamp.set_maximum_size(760)
        clamp.set_tightening_threshold(620)

        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=22)
        column.set_margin_top(22)
        column.set_margin_bottom(28)
        column.set_margin_start(16)
        column.set_margin_end(16)

        self.hero = HeroCard()
        self.hourly = HourlySection()
        self.daily = DailySection()
        self.details = DetailsSection()

        column.append(self.hero)
        column.append(self.hourly)
        column.append(self.daily)
        column.append(self.details)

        self.attribution = Gtk.Label(xalign=0.5)
        self.attribution.add_css_class("attribution")
        self.attribution.add_css_class("softer")
        self.attribution.set_wrap(True)
        column.append(self.attribution)

        clamp.set_child(column)
        scroller.set_child(clamp)
        return scroller

    # -- sidebar -------------------------------------------------------------

    def _reload_sidebar(self) -> None:
        child = self.places.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.places.remove(child)
            child = nxt

        entries = self._config.locations
        self._row_locations = [Location.from_dict(e) for e in entries]

        for index, location in enumerate(self._row_locations):
            self.places.append(self._place_row(index, location))

        self.sidebar_stack.set_visible_child_name("list" if entries else "empty")

        if entries:
            selected = min(self._config.selected, len(entries) - 1)
            row = self.places.get_row_at_index(selected)
            if row is not None:
                self.places.select_row(row)
        else:
            self.stack.set_visible_child_name("welcome")
            self.title_widget.set_title("Weather")
            self.title_widget.set_subtitle("")
            self.banner.set_revealed(False)

    def _place_row(self, index: int, location: Location) -> Gtk.ListBoxRow:
        row = Adw.ActionRow()
        row.set_title(GLib.markup_escape_text(location.name))
        if location.subtitle:
            row.set_subtitle(GLib.markup_escape_text(location.subtitle))

        temperature = Gtk.Label(label="")
        temperature.add_css_class("sidebar-temperature")
        temperature.add_css_class("soft")
        row.add_suffix(temperature)
        row._temperature_label = temperature

        row.add_suffix(self._place_menu(index, location))
        return row

    def _place_menu(self, index: int, location: Location) -> Gtk.MenuButton:
        button = Gtk.MenuButton()
        button.set_icon_name("view-more-symbolic")
        button.add_css_class("flat")
        button.set_valign(Gtk.Align.CENTER)

        popover = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_margin_top(4)
        box.set_margin_bottom(4)
        box.set_margin_start(4)
        box.set_margin_end(4)

        def action(label, icon, callback, destructive=False):
            item = Gtk.Button()
            item.add_css_class("flat")
            if destructive:
                item.add_css_class("destructive-action")
            content = Adw.ButtonContent()
            content.set_icon_name(icon)
            content.set_label(label)
            content.set_halign(Gtk.Align.START)
            item.set_child(content)

            def clicked(*_a):
                popover.popdown()
                callback()

            item.connect("clicked", clicked)
            box.append(item)

        if index > 0:
            action("Move Up", "go-up-symbolic", lambda: self._move(index, -1))
        if index < len(self._row_locations) - 1:
            action("Move Down", "go-down-symbolic", lambda: self._move(index, 1))
        action("Remove", "user-trash-symbolic",
               lambda: self._confirm_remove(index, location), destructive=True)

        popover.set_child(box)
        button.set_popover(popover)
        return button

    def _move(self, index: int, offset: int) -> None:
        selected = self._config.selected
        target = self._config.move_location(index, offset)
        if selected == index:
            self._config.selected = target
        elif selected == target:
            self._config.selected = index
        self._reload_sidebar()

    def _confirm_remove(self, index: int, location: Location) -> None:
        dialog = Adw.MessageDialog(
            transient_for=self,
            heading=f"Remove {location.name}?",
            body="Its cached forecast is deleted too. You can add it back at any time.",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("remove", "Remove")
        dialog.set_response_appearance("remove", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def responded(_dialog, response):
            if response == "remove":
                self._config.remove_location(index)
                self._reload_sidebar()
                if self._config.locations:
                    self.refresh()

        dialog.connect("response", responded)
        dialog.present()

    def _on_place_selected(self, _listbox, row) -> None:
        if row is None:
            return
        index = row.get_index()
        if index < 0 or index >= len(self._row_locations):
            return
        if index != self._config.selected:
            self._config.selected = index
        self.refresh()

    # -- loading -------------------------------------------------------------

    @property
    def _current_location(self) -> Location | None:
        entries = self._row_locations
        if not entries:
            return None
        return entries[min(self._config.selected, len(entries) - 1)]

    def refresh(self, force: bool = False) -> None:
        location = self._current_location
        if location is None:
            self.stack.set_visible_child_name("welcome")
            return

        self.title_widget.set_title(location.name)
        self.title_widget.set_subtitle(location.subtitle)

        self._generation += 1
        generation = self._generation

        if self.stack.get_visible_child_name() != "forecast" or force:
            if self.stack.get_visible_child_name() != "forecast":
                self.stack.set_visible_child_name("loading")

        self.spinner.set_visible(True)
        self.spinner.start()
        self.refresh_button.set_sensitive(False)

        tasks.run(
            lambda: api.fetch(location),
            lambda report: self._on_report(generation, report),
            lambda exc: self._on_error(generation, exc),
        )
        self._refresh_sidebar_temperatures()

    def _settle(self) -> None:
        self.spinner.stop()
        self.spinner.set_visible(False)
        self.refresh_button.set_sensitive(True)

    def _on_report(self, generation: int, report) -> None:
        if generation != self._generation:
            return
        self._settle()

        self.hero.update(report, self._config)
        self.hourly.update(report, self._config)
        self.daily.update(report, self._config)
        self.details.update(report, self._config)

        self.radar.set_utc_offset(report.utc_offset_seconds)
        if self.view_stack.get_visible_child_name() == "radar":
            self.radar.show_location(report.location, self._config)

        stamp = datetime.fromtimestamp(report.fetched_at) if report.fetched_at else None
        clock_24h = bool(self._config.get("clock_24h"))
        parts = ["Data by Open-Meteo.com (CC BY 4.0)"]
        if stamp:
            parts.append(f"updated {units.clock_text(stamp, clock_24h)}")
        self.attribution.set_label(" · ".join(parts))

        age = time.time() - report.fetched_at if report.fetched_at else 0
        if report.from_cache:
            when = (
                units.clock_text(stamp, clock_24h) if stamp else "an earlier session"
            )
            self.banner.set_title(f"Offline — showing the forecast saved at {when}.")
            self.banner.set_revealed(True)
        elif age > STALE_AFTER_SECONDS:
            self.banner.set_title("This forecast may be out of date.")
            self.banner.set_revealed(True)
        else:
            self.banner.set_revealed(False)

        self.stack.set_visible_child_name("forecast")

    def _on_error(self, generation: int, exc) -> None:
        if generation != self._generation:
            return
        self._settle()
        if self.stack.get_visible_child_name() == "forecast":
            self.banner.set_title(f"Could not refresh: {exc}")
            self.banner.set_revealed(True)
            return
        self.error_page.set_description(str(exc))
        self.stack.set_visible_child_name("error")

    def _refresh_sidebar_temperatures(self) -> None:
        locations = list(self._row_locations)
        if len(locations) < 2:
            self._apply_sidebar_temperature(0, None)
            return

        def work():
            results = []
            for location in locations:
                try:
                    results.append(api.fetch(location).current.temperature_c)
                except Exception:
                    results.append(None)
            return results

        tasks.run(
            work,
            self._apply_sidebar_temperatures,
            lambda _exc: None,
        )

    def _apply_sidebar_temperatures(self, temperatures) -> None:
        for index, value in enumerate(temperatures):
            self._apply_sidebar_temperature(index, value)

    def _apply_sidebar_temperature(self, index: int, celsius) -> None:
        row = self.places.get_row_at_index(index)
        label = getattr(row, "_temperature_label", None)
        if label is None:
            return
        if celsius is None:
            label.set_label("")
        else:
            label.set_label(
                units.temperature_text(celsius, self._config.get("temperature_unit"))
            )

    # -- auto refresh --------------------------------------------------------

    def _schedule_auto_refresh(self) -> None:
        if self._refresh_source:
            GLib.source_remove(self._refresh_source)
            self._refresh_source = 0
        minutes = int(self._config.get("auto_refresh_minutes") or 0)
        if minutes <= 0:
            return
        self._refresh_source = GLib.timeout_add_seconds(
            minutes * 60, self._auto_refresh_tick
        )

    def _auto_refresh_tick(self) -> bool:
        self.refresh(force=True)
        return GLib.SOURCE_CONTINUE

    # -- actions -------------------------------------------------------------

    def add_location(self) -> None:
        def selected(location: Location) -> None:
            index = self._config.add_location(location)
            self._config.selected = index
            self._reload_sidebar()
            self.refresh(force=True)
            self.split.set_show_content(True)

        LocationSearchWindow(self, selected).present()

    def open_preferences(self) -> None:
        def changed() -> None:
            self._schedule_auto_refresh()
            self.apply_radar_setting()
            self.refresh()

        PreferencesWindow(self, self._config, changed).present()

    def apply_settings(self) -> None:
        self._schedule_auto_refresh()
        self.apply_radar_setting()
        self.refresh()

    # -- teardown ------------------------------------------------------------

    def _on_close(self, *_args) -> bool:
        width, height = self.get_default_size()
        self._config.set(
            "window",
            {
                "width": width,
                "height": height,
                "maximized": self.is_maximized(),
            },
        )
        if self._refresh_source:
            GLib.source_remove(self._refresh_source)
            self._refresh_source = 0
        return False
