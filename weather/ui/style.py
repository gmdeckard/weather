"""Application stylesheet and the palette used by the Cairo-drawn widgets.

The palette mirrors the Adwaita named colours so the custom charts read as
part of the same design system rather than bolted on.
"""
from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gtk  # noqa: E402

CSS = b"""
.hero-temperature {
    font-size: 72px;
    font-weight: 200;
    letter-spacing: -3px;
}
.hero-condition {
    font-size: 17px;
    font-weight: 500;
}
.hero-feels {
    font-size: 13px;
}
.hero-range {
    font-size: 15px;
    font-weight: 500;
}
.section-heading {
    font-size: 13px;
    font-weight: 700;
    letter-spacing: 0.6px;
    text-transform: uppercase;
}
.metric-value {
    font-size: 19px;
    font-weight: 600;
}
.metric-label {
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.4px;
    text-transform: uppercase;
}
.day-name {
    font-weight: 600;
}
.sidebar-temperature {
    font-size: 17px;
    font-weight: 300;
}
.soft {
    opacity: 0.55;
}
.softer {
    opacity: 0.4;
}
.card-surface {
    background: @card_bg_color;
    border-radius: 14px;
    box-shadow: 0 1px 2px rgba(0, 0, 0, 0.06);
}
.attribution {
    font-size: 11px;
}
"""


def install() -> None:
    display = Gdk.Display.get_default()
    if display is None:
        return
    provider = Gtk.CssProvider()
    provider.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_display(
        display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )


def is_dark() -> bool:
    return Adw.StyleManager.get_default().get_dark()


class Palette:
    """Resolved RGBA tuples for the current light/dark state."""

    def __init__(self) -> None:
        dark = is_dark()
        self.dark = dark
        if dark:
            self.foreground = (1.0, 1.0, 1.0)
            self.accent = (0.47, 0.68, 0.93)
            self.cool = (0.42, 0.66, 0.95)
            self.mild = (0.96, 0.80, 0.25)
            self.warm = (0.95, 0.47, 0.20)
            self.grid = (1.0, 1.0, 1.0, 0.09)
        else:
            self.foreground = (0.0, 0.0, 0.0)
            self.accent = (0.21, 0.52, 0.89)
            self.cool = (0.25, 0.56, 0.90)
            self.mild = (0.93, 0.70, 0.07)
            self.warm = (0.86, 0.33, 0.00)
            self.grid = (0.0, 0.0, 0.0, 0.08)

    def fg(self, cr, alpha: float = 1.0) -> None:
        r, g, b = self.foreground
        cr.set_source_rgba(r, g, b, alpha)

    def set(self, cr, colour, alpha: float = 1.0) -> None:
        cr.set_source_rgba(colour[0], colour[1], colour[2], alpha)

    def temperature_colour(self, fraction: float):
        """Blend cool -> mild -> warm for a 0..1 position in a range."""
        fraction = max(0.0, min(1.0, fraction))
        if fraction < 0.5:
            t = fraction / 0.5
            a, b = self.cool, self.mild
        else:
            t = (fraction - 0.5) / 0.5
            a, b = self.mild, self.warm
        return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))
