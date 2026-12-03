# Flight Tracker

A desktop app for Windows and macOS that tracks round-trip airfares for a route
across a grid of departure dates and trip lengths. It re-checks prices in the
background, keeps the history of every combination, and alerts you when a fare
drops to your target price.

![Flight Tracker showing a grid of AUS to MCO fares](docs/screenshot.png)

## Contents

- [How it works](#how-it-works)
- [Requirements](#requirements)
- [Sharing with friends](#sharing-with-friends)
- [Get the code](#get-the-code)
- [Build on Windows](#build-on-windows)
- [Build on macOS](#build-on-macos)
- [Run without building](#run-without-building)
- [Using the app](#using-the-app)
- [Running in the background](#running-in-the-background)
- [Avoiding blocks from Google](#avoiding-blocks-from-google)
- [Where your data lives](#where-your-data-lives)
- [Updating](#updating)
- [Troubleshooting](#troubleshooting)
- [Project layout](#project-layout)
- [Development notes](#development-notes)

## How it works

Prices come from Google Flights through the open-source
[`faster-flights`](https://pypi.org/project/faster-flights/) library, which reads
the same results page you see in a browser. There is no API key and no cost.

Two things to know about that:

- **It is not an official Google service.** Searching too fast can get you
  temporarily blocked, so the app searches slowly on purpose and backs off
  automatically when Google pushes back.
- **Google can change its site at any time.** If that breaks searches, updating
  `faster-flights` usually fixes it (see [Updating](#updating)). All
  Google-specific code is in `tracker/search.py`.

The interface is HTML, CSS and JavaScript shown in a native desktop window by
[pywebview](https://pywebview.flowrl.com/). Everything is stored locally in a
SQLite database on your computer.

## Requirements

| | Windows | macOS |
|---|---|---|
| OS version | Windows 10 or 11 | macOS 12 or newer recommended |
| Python | 3.10 or newer (3.12 recommended) | 3.10 or newer (3.12 recommended) |
| Other | Microsoft Edge WebView2 (built into Windows 10 and 11) | Nothing extra |
| Git | [git-scm.com](https://git-scm.com/download/win) | Built in (install Xcode Command Line Tools when prompted) |

Each platform's app must be built on that platform. A Windows build won't run on
a Mac, and the reverse.

## Sharing with friends

GitHub builds both apps for you. Friends don't need Python or this code: they
download a zip from the repository's **Releases** page and follow
[docs/INSTALL.md](docs/INSTALL.md), which is also the text of every release
page.

To publish a version:

1. Set `__version__` in `tracker/__init__.py`, for example `"1.2.0"`, and commit.
2. Push a matching tag:

   ```
   git tag v1.2.0
   git push origin main v1.2.0
   ```

3. The **Build and release** workflow (`.github/workflows/release.yml`) runs the
   tests, builds `FlightTracker-1.2.0-Windows.zip` on Windows and
   `FlightTracker-1.2.0-macOS.zip` on a Mac, starts each packaged app once to
   check it loads, and publishes the release. It takes about 10 minutes.

To try a build without releasing it, open the **Actions** tab, choose **Build
and release**, and click **Run workflow**. The zips appear under the run's
**Artifacts**.

Copies installed from a release check GitHub for newer releases and show
**Version … is available** in the status bar. Copies you build yourself skip
that check.

Limits worth knowing:

- **The apps aren't code-signed**, so Windows and macOS warn on first launch.
  docs/INSTALL.md walks friends through it. Removing the warnings needs an
  Apple Developer account ($99 a year) and a Windows code-signing certificate.
- **The Mac build is for Apple Silicon** (M1 and newer), because GitHub's
  standard Mac builders are Apple Silicon.
- **Private repositories** use GitHub Actions minutes, and Mac minutes count
  10 times. A release takes roughly 15 minutes of Windows time and 5 of Mac
  time (about 65 counted minutes). Public repositories don't use minutes.
- Friends' downloads need access to the repository, so a public repository is
  the simplest way to share.

## Get the code

```
git clone <your repository URL>
cd flight_tracker
```

Or download the repository as a ZIP from your Git host and extract it somewhere
permanent, such as your Documents folder. Don't run the build from inside the
ZIP.

## Build on Windows

1. **Install Python 3.12** from
   [python.org/downloads/windows](https://www.python.org/downloads/windows/).
   On the first installer screen, tick **Add python.exe to PATH**.
2. **Open a Command Prompt in the project folder.** In File Explorer, open the
   `flight_tracker` folder, click the address bar, type `cmd` and press Enter.
3. **Run the build:**

   ```
   build_windows.bat
   ```

   The first build takes a few minutes. It creates a private Python environment
   in `.venv`, installs the libraries, and packages the app.
4. **Open the app** at `dist\Flight Tracker\Flight Tracker.exe`. Right-click it
   to pin it to Start or the taskbar. Keep the whole `dist\Flight Tracker`
   folder together; the .exe needs the files beside it.

Notes:

- **Don't run the build as administrator.** It isn't needed, and it can leave
  files that your normal account can't read later (see
  [Troubleshooting](#troubleshooting)).
- **SmartScreen warning:** the app isn't code-signed, so Windows may warn the
  first time. Choose **More info**, then **Run anyway**.
- **Blank window:** install the WebView2 "Evergreen Bootstrapper" from
  Microsoft's WebView2 download page.

## Build on macOS

1. **Install Python 3.12** from
   [python.org/downloads/macos](https://www.python.org/downloads/macos/). The
   Python that ships with macOS is usually too old.
2. **Open Terminal in the project folder.** Type `cd ` (with a space), drag the
   `flight_tracker` folder onto the Terminal window, and press Return.
3. **Run the build:**

   ```
   bash build_mac.sh
   ```

4. **Install the app:** drag `dist/Flight Tracker.app` into **Applications** and
   open it from there.

Notes:

- The first price alert may ask you to allow notifications.
- If macOS says the app is from an unidentified developer (for example after
  copying it to another Mac), right-click it, choose **Open**, then **Open**
  again.

## Run without building

Useful while changing the code. These create the same `.venv` as the build
scripts and start the app directly.

| | Windows | macOS |
|---|---|---|
| Real prices | `run_from_source.bat` | `bash run_from_source.sh` |
| Made-up prices | `run_from_source.bat mock` | `bash run_from_source.sh mock` |

Mock mode uses a separate `demo.db` in the project folder, so it never touches
your real routes or contacts Google.

To work on the interface in a normal web browser (with its developer tools):

```
python app.py --browser
```

then open http://127.0.0.1:8765/.

## Using the app

- **Add a route:** in **From** and **To**, type a city, airport name, state or
  code ("orlando", "o'hare", "florida", "MCO") and pick from the list. Choose
  **All … area** to track every airport in a metro area at once, such as JFK,
  LGA and EWR for New York; you can remove any of them. Then pick the travelers
  and cabin, a first and last departure date up to 120 days apart, the days of
  the week you'd leave on, and the trip lengths you'd consider, in nights. The
  form shows how many searches that is and how long one full check takes.
- **Metro areas** search every airport pair for each square and keep the
  cheapest, so 3 airports take 3 times as many searches. The side panel shows
  which airports the fare is between. A route can have up to 6 airport pairs.
- **Travelers:** prices are totals for the whole group, as Google shows them,
  so set alert prices for the whole group too. Airports, travelers and cabin
  can't change after a route is added, because the price history would mix
  different trips.
- **The grid:** each square is the cheapest round trip for that
  departure date and trip length. Green is cheaper, rose is pricier, and the
  yellow corner marks the lowest fare. An arrow shows the change since the
  previous check.
- **Nonstop only:** switches every square to the cheapest nonstop fare.
- **Details:** click a square to see its price history and open that exact
  search in Google Flights. After three checks it also shows how the price
  compares: lowest seen, average, and whether it's below or above average. With nothing selected, the side panel shows the
  route's lowest fare over time.
- **Alerts:** set an alert price when adding or editing a route. You get a
  desktop notification, plus an entry under **Alerts**, when any combination
  reaches it, and again only if it drops further. Tick **Only alert on nonstop
  fares** to ignore connecting flights.
- **Phone alerts:** install the free [ntfy](https://ntfy.sh) app, then in
  **Settings** click **Make one up for me** under Phone alerts and subscribe to
  that topic in ntfy. **Send test** checks it. Tapping an alert opens the fare in
  Google Flights. Anyone who knows a topic name can read it, so keep it
  hard to guess, or use a full `https://` link to your own ntfy server.
- **Refresh now:** checks every combination immediately instead of waiting for
  the schedule.

## Running in the background

| | Windows | macOS |
|---|---|---|
| Where the icon lives | Near the clock (may be under the ^ arrow) | Menu bar, top of the screen |
| Start at sign-in | Settings, **Start with Windows** | Settings, **Start when I log in** |

- Click the icon to open the window. Its menu has **Pause searches** and
  **Quit**. Hovering shows what it is doing.
- **Closing the window keeps checks running.** To stop the app completely,
  choose **Quit** from the icon's menu, or turn off the "keep checking" option
  in **Settings**.
- Opening the app while it's already running brings up the existing window, so
  two copies never search at once.
- On macOS, reopen the window from the menu bar icon; clicking the app in the
  Dock doesn't bring it back.
- If you move the app, turn the start-at-sign-in option off and on again so it
  points to the new location.

Checks only run while the app is running. A sleeping computer doesn't check.

## Avoiding blocks from Google

The app runs one search at a time with a randomized pause (10 seconds by
default) and re-checks each route only every few hours. A 14-day window with 4
trip lengths is 56 searches, about 12 minutes per full check.

If Google refuses a request, the status bar turns red and all searches pause for
45 minutes, then resume where they left off. If that happens often:

1. Track fewer dates or trip lengths per route.
2. Check less often (every 12 or 24 hours).
3. Raise **Seconds between searches** in **Settings**.
4. Add a rotating residential proxy in **Settings**, in the form
   `http://username:password@host:port`. Proxy services are paid, and the
   provider can see which routes you search.

## Where your data lives

| | Windows | macOS |
|---|---|---|
| Routes and price history | `%APPDATA%\FlightTracker\tracker.db` | `~/Library/Application Support/FlightTracker/tracker.db` |
| Error log | `tracker.log` in the same folder | `tracker.log` in the same folder |
| Start-at-sign-in entry | Registry: `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\FlightTracker` | `~/Library/LaunchAgents/app.flighttracker.background.plist` |

Your data is outside the project folder, so rebuilding, updating or deleting the
app keeps it, and it never ends up in git. To start fresh, quit the app and
delete `tracker.db`. Windows and Mac keep separate data.

To point the app at a different database, set the `FLIGHT_TRACKER_DB`
environment variable to a file path.

## Updating

To pull new code and rebuild:

```
git pull
```

then quit the app (icon menu, **Quit**) and run the build script again. The
build refuses to run while the app is open, because it can't replace a running
file.

If every search starts failing, Google has probably changed its site. Update the
search library and rebuild, then publish a new release so friends get the fix
(see [Sharing with friends](#sharing-with-friends)).

Windows:

```
.venv\Scripts\activate
pip install --upgrade faster-flights
build_windows.bat
```

macOS:

```
source .venv/bin/activate
pip install --upgrade faster-flights
bash build_mac.sh
```

## Troubleshooting

**The build window flashes and closes, or nothing happens.** Run it from a
Command Prompt (Windows) or Terminal (macOS) as described above so you can read
the output. Make sure the project is extracted, not opened inside a ZIP. On
Windows, if the ZIP came from the internet, right-click it, choose
**Properties**, tick **Unblock**, and extract again.

**`Permission denied` in pip's cache, or in `.venv`.** An earlier build was run
as administrator. Delete the `.venv` folder (from an administrator Command
Prompt with `rmdir /s /q .venv` if normal deletion is refused), then build again
as your normal user.

**"Flight Tracker is still running, so it can't be replaced."** Quit it from the
tray or menu bar icon. On Windows you can also end `Flight Tracker.exe` in Task
Manager.

**The window opens but shows an error toast.** Check `tracker.log` (see
[Where your data lives](#where-your-data-lives)) and look for the first error.

**Prices differ from Google Flights by a few dollars.** Google sometimes shows
slightly different fares minute to minute. A consistent large gap is worth
reporting. The app reads both the "Top" and "Other" flight sections and Google's
own lowest-price figure for each search.

**Southwest or another airline is missing.** The app only sees what Google
Flights shows for that search.

**No tray or menu bar icon.** Check `tracker.log`. If the icon can't be created,
the app shows its window instead, so it is never running invisibly.

## Project layout

```
app.py                  entry point: window, tray, single-instance check, --browser mode
requirements.txt        Python libraries
flight_tracker.spec     PyInstaller recipe for both platforms
build_windows.bat       packages Flight Tracker.exe with PyInstaller
build_mac.sh            packages Flight Tracker.app with PyInstaller
run_from_source.bat     run without packaging (Windows)
run_from_source.sh      run without packaging (macOS)
tracker/
  search.py             one Google Flights search per grid square (the only Google-specific code)
  scheduler.py          background checks, pacing, block backoff, alerts
  db.py                 SQLite storage: routes, history, alerts, settings
  api.py                functions the interface calls, with input checks
  tray.py               tray / menu bar icon
  startup.py            start at sign-in (Windows registry, macOS LaunchAgent)
  notify.py             desktop and phone (ntfy) notifications
  airports.py           airport and metro-area lookup
  updates.py            "new version available" check against GitHub Releases
  paths.py              where data and bundled files live
ui/
  index.html, style.css, app.js   the interface
  airports.json         airport list for search (built by scripts/build_airports.py)
scripts/
  build_airports.py     rebuilds ui/airports.json from OurAirports data
tests/
  test_tracker.py       route checks, grid, multi-airport results, alerts, migration
.github/workflows/
  tests.yml             runs the tests on every push
  release.yml           builds both apps and publishes a release for a v* tag
assets/
  icon.png, icon.ico, icon.icns   app icons
docs/
  INSTALL.md            install guide for friends (also the release page text)
  screenshot.png
```

## Development notes

- **Command-line options:** `python app.py --background` starts hidden in the
  tray or menu bar (what start-at-sign-in uses). `--browser` serves the
  interface at `http://127.0.0.1:8765/` instead of opening a window; `--port`
  changes the port.
- **Environment variables:** `FLIGHT_TRACKER_MOCK=1` uses made-up prices;
  `FLIGHT_TRACKER_DB=<path>` uses a different database file.
- **Changing the price source:** `tracker/search.py` exposes one function,
  `search_cell(origin, dest, dep, nights, proxy, adults, children, cabin)`, which
  prices one airport pair and returns a dict with the cheapest price, cheapest
  nonstop price, airlines and stops, or raises `Blocked`. Any other source (a
  paid API, for example) only needs to provide the same function. The
  scheduler merges metro-area pairs with `combine_results`.
- **Tests:** `pip install pytest`, then `python -m pytest tests`. They need only
  the standard library, use temporary databases, and never contact Google.
- **Airport list:** `python scripts/build_airports.py` downloads the latest
  [OurAirports](https://ourairports.com/data/) data (public domain) and rewrites
  `ui/airports.json`. Metro areas are listed at the top of that script. Airports
  are stored under the code Google Flights uses, and old codes still work: Palm
  Beach is DJT, and typing PBI finds it.
- **Database changes:** new columns go in `MIGRATIONS` in `tracker/db.py`, so
  existing databases are upgraded when the app starts.
- **Line endings:** `.gitattributes` keeps `.bat` files with Windows line
  endings and `.sh` files with Unix line endings. If you edit them, don't let
  your editor convert them, or they may stop running.