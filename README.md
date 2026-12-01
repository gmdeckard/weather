# Weather

A weather app for the Linux desktop, in the spirit of the Windows Weather app,
with no tracking of any kind.

Built with GTK4 and libadwaita, so it looks and behaves like a native GNOME
application: system light/dark theme, system accent colour, adaptive layout
that collapses to a single pane on narrow windows.

## What it shows

- **Current conditions** — temperature, apparent temperature, condition, today's high and low
- **48-hour forecast** — a smooth temperature curve with precipitation probability, per-hour icons, midnight dividers and a "now" marker
- **7-day forecast** — high/low shown as a coloured segment of the whole week's range, so you can read the trend at a glance
- **Details** — humidity, wind and gusts with bearing, pressure, precipitation, cloud cover, sunrise, sunset, UV index
- **Multiple places** — a sidebar of saved locations, each showing its current temperature, reorderable
- **Offline** — the last forecast per place is cached locally and shown with a banner when the network is unavailable

## Privacy

This is the whole story:

| | |
|---|---|
| Analytics / telemetry | **None** |
| Crash reporting | **None** |
| Advertising or install identifiers | **None** |
| Accounts or API keys | **None** |
| Cookies | **None** — the HTTP opener has no cookie processor |
| Referrer header | **Suppressed** |
| User-Agent | A fixed, generic string carrying no user, machine or install identity |
| IP-based geolocation | **Never used** — places are only ever added by typing a name |
| Third-party code | **None** — standard library and the system GTK stack only |

Three hosts are contacted, none of which needs an account or an API key:

1. **Forecast** (`open-meteo.com`) — sends a latitude and longitude *rounded
   to three decimal places* (~100 m) plus the list of weather variables
   requested.
2. **Place search** (`open-meteo.com`) — sends only the text you type into the
   search field.
3. **Radar imagery**, and only while the Radar tab is open — sends the map area
   you are looking at, to `mapservices.weather.noaa.gov` inside the United
   States or `api.rainviewer.com` elsewhere. Coastlines and borders are drawn
   from a file that ships with the app, so panning fetches nothing. Turn the
   tab off in Preferences and neither host is ever contacted. Radar frames are
   held in memory only and never written to disk.

All network code lives in a single file, [`weather/api.py`](weather/api.py).
Read it and you have read every byte that leaves the machine.

Stored locally, and nowhere else:

- `~/.config/privacy-weather/settings.json` — units, saved places, window size
- `~/.cache/privacy-weather/*.json` — last forecast per place, for offline use

Both are plain JSON. Delete the directories and the app is factory-fresh.
The Privacy page in Preferences restates all of this in the app itself, with a
button to clear the cache.

## Requirements

Ubuntu / Debian:

```bash
sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1 libadwaita-1-0
```

Fedora:

```bash
sudo dnf install python3-gobject gtk4 libadwaita python3-cairo
```

Arch:

```bash
sudo pacman -S python-gobject gtk4 libadwaita python-cairo
```

Needs GTK 4.12+ and libadwaita 1.4+. No `pip install` step — there are no
Python dependencies beyond the standard library.

## Running

```bash
./run.sh
```

or

```bash
python3 -m weather
```

### Installing a desktop entry

```bash
install -Dm644 data/io.github.gdeckard.Weather.desktop \
  ~/.local/share/applications/io.github.gdeckard.Weather.desktop
sed -i "s|^Exec=.*|Exec=$PWD/run.sh|" \
  ~/.local/share/applications/io.github.gdeckard.Weather.desktop
```

## Keyboard shortcuts

| Shortcut | Action |
|---|---|
| `Ctrl+R` / `F5` | Refresh |
| `Ctrl+N` | Add a place |
| `Ctrl+,` | Preferences |
| `Ctrl+Q` | Quit |

## Layout

```
weather/
  api.py        the only module that touches the network
  config.py     XDG settings + saved places
  models.py     plain dataclasses, always metric
  units.py      display-time conversion and formatting
  wmo.py        WMO weather code -> label + Adwaita icon
  app.py        Adw.Application, actions, shortcuts
  ui/
    window.py       main window, sidebar, refresh logic
    cards.py        hero, hourly, 7-day and details panels
    graph.py        Cairo temperature curve and range bars
    search.py       add-a-place dialog
    preferences.py  units, general, privacy
    style.py        stylesheet + chart palette
    tasks.py        thread -> main loop dispatch
tests/smoke.py  headless widget construction + render test
```

Measurements are held in metric throughout and converted only for display, so
switching units is instant and never causes another download.

## Credits

Weather data by [Open-Meteo](https://open-meteo.com), licensed CC BY 4.0.

Radar imagery by [NOAA / National Weather
Service](https://www.weather.gov/) inside the United States and by
[RainViewer](https://www.rainviewer.com/) elsewhere.

Coastlines, borders and state lines from [Natural
Earth](https://www.naturalearthdata.com/), public domain.
