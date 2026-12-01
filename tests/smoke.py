"""Headless smoke test: builds every widget and renders a frame.

Run under a virtual display:
    xvfb-run -a python3 tests/smoke.py [--screenshot out.png]
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, Gtk  # noqa: E402

from weather.config import Config  # noqa: E402
from weather.models import Current, Day, Hour, Location, Report  # noqa: E402
from weather.ui import style  # noqa: E402
from weather.ui.cards import DailySection, DetailsSection, HeroCard, HourlySection  # noqa: E402
from weather.ui.preferences import PreferencesWindow  # noqa: E402
from weather.ui.search import LocationSearchWindow  # noqa: E402
from weather.ui.window import WeatherWindow  # noqa: E402


def fake_report() -> Report:
    now = datetime.now().replace(minute=0, second=0, microsecond=0)
    location = Location(
        name="Reykjavik", latitude=64.147, longitude=-21.94,
        admin1="Capital Region", country="Iceland",
        country_code="IS", timezone="Atlantic/Reykjavik",
    )
    current = Current(
        time=now, temperature_c=3.4, apparent_c=-1.2, humidity=81,
        precipitation_mm=0.4, weather_code=71, cloud_cover=93,
        pressure_hpa=996.0, wind_kmh=34.0, wind_gust_kmh=58.0,
        wind_direction=287.0, is_day=True,
    )
    hourly = [
        Hour(
            time=now + timedelta(hours=i),
            temperature_c=3.0 + 6.0 * __import__("math").sin(i / 7.0),
            weather_code=[0, 2, 3, 61, 71, 95][i % 6],
            precipitation_probability=(i * 13) % 100,
            precipitation_mm=0.2 * (i % 4),
            is_day=6 <= (now + timedelta(hours=i)).hour < 18,
        )
        for i in range(60)
    ]
    daily = [
        Day(
            date=now + timedelta(days=i), weather_code=[3, 71, 61, 0, 2, 95, 45][i],
            high_c=6.0 - i * 0.7, low_c=-2.0 - i * 0.9,
            sunrise=now.replace(hour=10, minute=48),
            sunset=now.replace(hour=15, minute=42),
            precipitation_probability=[90, 70, 40, 5, 15, 80, 30][i],
            precipitation_mm=[4.2, 2.1, 0.8, 0.0, 0.3, 6.0, 0.1][i],
            wind_max_kmh=40 + i * 3, uv_index_max=0.3 + i * 0.2,
        )
        for i in range(7)
    ]
    return Report(
        location=location, current=current, hourly=hourly, daily=daily,
        utc_offset_seconds=0, timezone="Atlantic/Reykjavik",
        fetched_at=__import__("time").time(), from_cache=False,
    )


FAILURES: list[str] = []


def check(name: str, fn) -> None:
    try:
        fn()
        print(f"  ok    {name}")
    except Exception as exc:
        FAILURES.append(f"{name}: {type(exc).__name__}: {exc}")
        print(f"  FAIL  {name}: {type(exc).__name__}: {exc}")


def main() -> int:
    screenshot = None
    if "--screenshot" in sys.argv:
        screenshot = sys.argv[sys.argv.index("--screenshot") + 1]

    Adw.init()
    style.install()
    config = Config()
    report = fake_report()

    print("panels:")
    for name, factory in (
        ("HeroCard", HeroCard),
        ("HourlySection", HourlySection),
        ("DailySection", DailySection),
        ("DetailsSection", DetailsSection),
    ):
        def build(factory=factory):
            panel = factory()
            panel.update(report, config)
        check(name, build)

    app = Adw.Application(application_id="io.github.gdeckard.Weather.Smoke")
    holder: dict = {}

    def on_activate(application):
        print("window:")

        def build_window():
            window = WeatherWindow(application, config)
            holder["window"] = window
            window.set_default_size(1000, 780)
            window.present()

        check("WeatherWindow construct + present", build_window)

        window = holder.get("window")
        if window is not None:
            print("dialogs:")
            check("LocationSearchWindow",
                  lambda: LocationSearchWindow(window, lambda _l: None))
            check("PreferencesWindow",
                  lambda: PreferencesWindow(window, config, lambda: None))

            print("render:")

            def render():
                # Force the forecast view with known-good data and draw a frame.
                window.hero.update(report, config)
                window.hourly.update(report, config)
                window.daily.update(report, config)
                window.details.update(report, config)
                # The stack cross-fade is driven by wall-clock time, so
                # draining pending events does not finish it and the
                # screenshot catches the empty state fading out. Switch
                # instantly instead: the test wants the settled frame.
                window.stack.set_transition_type(Gtk.StackTransitionType.NONE)
                window.stack.set_visible_child_name("forecast")
                for _ in range(80):
                    while GLib.MainContext.default().pending():
                        GLib.MainContext.default().iteration(False)
                paintable = Gtk.WidgetPaintable.new(window)
                if paintable.get_intrinsic_width() <= 0:
                    raise RuntimeError("window reported zero width after layout")

            check("frame render (incl. Cairo charts)", render)

            if screenshot:
                def shoot():
                    snapshot = Gtk.Snapshot()
                    width = window.get_width() or 1000
                    height = window.get_height() or 780
                    window.do_snapshot(window, snapshot)
                    node = snapshot.to_node()
                    if node is None:
                        raise RuntimeError("snapshot produced no render node")
                    import cairo

                    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
                    cr = cairo.Context(surface)
                    node.draw(cr)
                    surface.write_to_png(screenshot)
                    print(f"        wrote {screenshot} ({width}x{height})")

                check("screenshot", shoot)

        GLib.timeout_add(300, lambda: (application.quit(), False)[1])

    app.connect("activate", on_activate)
    app.run([])

    print()
    if FAILURES:
        print(f"{len(FAILURES)} FAILURE(S):")
        for failure in FAILURES:
            print(f"  - {failure}")
        return 1
    print("all smoke checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
