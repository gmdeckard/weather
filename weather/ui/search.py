"""Add-a-location dialog.

Search is by place name only. The app never performs IP-based geolocation and
never reads system location services, so nothing about where you are is
inferred without you typing it.
"""
from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, Gtk  # noqa: E402

from .. import api
from . import tasks

DEBOUNCE_MS = 450


class LocationSearchWindow(Adw.Window):
    def __init__(self, parent, on_selected) -> None:
        super().__init__(transient_for=parent, modal=True)
        self.set_title("Add Location")
        self.set_default_size(460, 520)
        self._on_selected = on_selected
        self._timeout_id = 0
        self._generation = 0

        view = Adw.ToolbarView()

        header = Adw.HeaderBar()
        header.set_show_end_title_buttons(False)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_: self.close())
        header.pack_start(cancel)
        view.add_top_bar(header)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)

        self.entry = Gtk.SearchEntry()
        self.entry.set_placeholder_text("Search for a city or town")
        self.entry.set_margin_top(12)
        self.entry.set_margin_bottom(12)
        self.entry.set_margin_start(12)
        self.entry.set_margin_end(12)
        self.entry.connect("search-changed", self._on_changed)
        self.entry.connect("activate", lambda *_: self._search_now())
        content.append(self.entry)

        self.stack = Gtk.Stack()
        self.stack.set_vexpand(True)
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)

        self.placeholder = Adw.StatusPage()
        self.placeholder.set_icon_name("system-search-symbolic")
        self.placeholder.set_title("Search for a place")
        self.placeholder.set_description(
            "Type a city name. Only the text you type is sent, "
            "and only to open-meteo.com."
        )
        self.stack.add_named(self.placeholder, "placeholder")

        spinner_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        spinner_box.set_valign(Gtk.Align.CENTER)
        spinner = Gtk.Spinner()
        spinner.set_size_request(32, 32)
        spinner.start()
        spinner_box.append(spinner)
        self.stack.add_named(spinner_box, "loading")

        self.empty = Adw.StatusPage()
        self.empty.set_icon_name("edit-find-symbolic")
        self.empty.set_title("No matches")
        self.stack.add_named(self.empty, "empty")

        self.error = Adw.StatusPage()
        self.error.set_icon_name("network-offline-symbolic")
        self.error.set_title("Search failed")
        self.stack.add_named(self.error, "error")

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.results = Gtk.ListBox()
        self.results.set_selection_mode(Gtk.SelectionMode.NONE)
        self.results.add_css_class("boxed-list")
        self.results.set_margin_start(12)
        self.results.set_margin_end(12)
        self.results.set_margin_bottom(12)
        self.results.set_valign(Gtk.Align.START)
        scroller.set_child(self.results)
        self.stack.add_named(scroller, "results")

        self.stack.set_visible_child_name("placeholder")
        content.append(self.stack)

        view.set_content(content)
        self.set_content(view)

        self.entry.grab_focus()

    # -- search flow ---------------------------------------------------------

    def _on_changed(self, *_args) -> None:
        if self._timeout_id:
            GLib.source_remove(self._timeout_id)
            self._timeout_id = 0
        text = self.entry.get_text().strip()
        if len(text) < 2:
            self.stack.set_visible_child_name("placeholder")
            return
        self._timeout_id = GLib.timeout_add(DEBOUNCE_MS, self._search_now)

    def _search_now(self) -> bool:
        self._timeout_id = 0
        query = self.entry.get_text().strip()
        if len(query) < 2:
            return GLib.SOURCE_REMOVE

        self._generation += 1
        generation = self._generation
        self.stack.set_visible_child_name("loading")

        tasks.run(
            lambda: api.geocode(query),
            lambda results: self._show_results(generation, results),
            lambda exc: self._show_error(generation, exc),
        )
        return GLib.SOURCE_REMOVE

    def _clear_results(self) -> None:
        child = self.results.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.results.remove(child)
            child = nxt

    def _show_results(self, generation, locations) -> None:
        if generation != self._generation:
            return
        self._clear_results()
        if not locations:
            self.empty.set_description(
                f"Nothing found for “{self.entry.get_text().strip()}”."
            )
            self.stack.set_visible_child_name("empty")
            return

        for location in locations:
            row = Adw.ActionRow()
            row.set_title(GLib.markup_escape_text(location.name))
            if location.subtitle:
                row.set_subtitle(GLib.markup_escape_text(location.subtitle))
            row.set_activatable(True)
            row.add_suffix(Gtk.Image.new_from_icon_name("list-add-symbolic"))
            row.connect("activated", self._pick, location)
            self.results.append(row)

        self.stack.set_visible_child_name("results")

    def _show_error(self, generation, exc) -> None:
        if generation != self._generation:
            return
        self.error.set_description(str(exc))
        self.stack.set_visible_child_name("error")

    def _pick(self, _row, location) -> None:
        self._on_selected(location)
        self.close()
