# homeKiosk

A small, dependency-free calendar kiosk for Debian devices. It serves a static
calendar page showing the previous week, this week, and the next two weeks.
On shorter displays it drops the previous week, then the second and first
upcoming weeks in that order. It imports events from a public Apple iCloud
calendar subscription link or an authenticated private CalDAV calendar. The
server uses Python's standard library; no virtual environment or package
installation is required.

## Run

Run the server from the project directory. On Debian:

```sh
python3 server.py
```

On Windows, use PowerShell:

```powershell
py server.py
```

Open `http://127.0.0.1:8000` in your browser. Do not use VS Code Live Server:
it serves the page files but does not provide the calendar API.

To preview the calendar with generated sample events instead of your configured
calendar, run this in a separate terminal:

```sh
# Windows PowerShell
py server.py --mock --port 8001

# Debian
python3 server.py --mock --port 8001
```

Open `http://127.0.0.1:8001`. Mock mode generates events around the current week
and does not read `calendar.ini` or contact iCloud. Use
`Ctrl+C` in that terminal to stop it. Omitting `--mock` continues to use your
configured calendar.

For the kiosk setup, install Chromium and Cage, then launch Chromium with:

```sh
cage -- chromium --kiosk http://127.0.0.1:8000
```

On a headless Debian installation (without a desktop environment), configure
the current account to start the real-data server and launch Chromium fullscreen
under Cage on boot:

```sh
sudo bash ./scripts/setup-debian-kiosk.sh
```

Run this from the cloned project directory as the account that will own the
kiosk; `sudo` will select that account automatically. You can also specify an
existing account explicitly with `sudo bash ./scripts/setup-debian-kiosk.sh USER`.
Before running it, configure `calendar.ini` as described below. The installer
validates that file, installs Python, Chromium, Cage, and the Noto color emoji
font, enables the real-data server, and configures tty1 autologin to start the
fullscreen browser. Reboot after setup. Connect a display to the computer;
“headless” here means no desktop environment is required, not that Cage can run
without a display/DRM seat. Setup and runtime errors are printed with the
relevant systemd service or log command. The installer is safe to rerun: it
refreshes the managed services, installs any newly required packages, restarts
the calendar server, and leaves the existing kiosk startup configuration in
place.

Create a `calendar.ini` file alongside `server.py`. Add one named section for
each calendar; the server loads and combines every section:

```ini
[calendar.personal]
type = icloud
url = https://p107-caldav.icloud.com/your-private-calendar
username = yourname@example.com
password = abcd-efgh-ijkl-mnop

[calendar.holidays]
type = holiday
locale = danish
language = da
color = green

[calendar.radicale]
type = caldav
url = https://radicale.example/user/calendar/
username = your-radicale-user
password = your-radicale-password
color = green

[calendar.family]
type = icloud
url = https://p107-caldav.icloud.com/your-private-calendar
username = yourname@example.com
password = abcd-efgh-ijkl-mnop
match-people = true

[person.dad]
color = red
emoji = 👨
prefixes = Dad, John, Father
birthday = 1980-03-30

[person.mom]
color = blue
emoji = 👩
prefixes = Mom, Jane, Mother

[settings]
refresh-rate = 15
update-interval-minutes = 30
strip-person-prefixes = true
locale = de-DE
dark-mode = false
show-week-numbers = true
```

Set `color` to color every event in a calendar. Define people in separate
`[person.NAME]` sections with dedicated `color`, `emoji`, and `prefixes`
options. Prefixes identify a person at the start of event titles. Set
`match-people = true` on each calendar where person-prefix matching should be
used; it defaults to `false`. Matching is case-insensitive, uses the longest
matching prefix, and supports multiple people joined by “and”, “&”, “+”, or
commas. Matched names are replaced by their emojis by default, and events with
multiple people get diagonal stripes in their colors. Set
`[settings] strip-person-prefixes = false` to keep the names and add the emojis
before the original title. The optional `birthday` value uses `YYYY-MM-DD`;
the person's emoji and age for that year appear on the corresponding date in
the calendar header. Colors may be standard CSS color names or hex values.
Leap-day birthdays appear only in leap years. To migrate existing
`person-NAME = color | emoji | prefixes` entries, move each to a
`[person.NAME]` section and add `match-people = true` to calendars that should
use those prefixes. The older `color-COLOR = prefix, prefix` form remains
supported.

Holiday calendars use Google's public holiday feeds and need no URL or
credentials. Set `type = holiday` and provide `locale` as the locale name used
in the Google holiday calendar ID; for example, `danish` selects Denmark's
official holidays. Set `language` to a two- or three-letter Google Calendar
language code, such as `da`, to localize holiday names. It defaults to `en`.
See the [Google holiday calendar list](https://gist.github.com/dhoeric/76bd1c15168ee0ee61ad3bf1730dcb65)
for available locale names. You can set `color` to style all holidays from
that calendar.

`[settings] refresh-rate` sets how often (in minutes) the page fetches updated
calendar data after each request finishes. Set it to `0`, or omit it, to disable
automatic refreshing.

`[settings] locale` sets the language tag used for weekday and month names (for
example, `de-DE` or `da-DK`). Omit it or leave it empty to use the browser's
default language.

`[settings] dark-mode` enables the dark color scheme when set to `true`. It
defaults to `false`, which uses the light color scheme.

`[settings] show-week-numbers` displays ISO week numbers in a narrow column on
the left of the calendar. It defaults to `true`; set it to `false` to hide them.

`[settings] update-interval-minutes` controls automatic deployment checks on a
configured Debian kiosk. When the interval elapses, the updater fetches
`origin/main`; if it finds newer commits, it resets the checkout to
`origin/main`, discarding local commits and changes. Setup is then rerun and
the kiosk browser restarted. Set it to `0`, or omit it, to disable deployment
checks. The updater uses `git reset --hard` and `git clean`, but verifies that
`calendar.ini` is ignored and explicitly excludes it from cleanup. Failures are
reported in
`homekiosk-updater.service` logs and retried. Check logs with
`sudo journalctl -u homekiosk-updater.service`.

For each private iCloud calendar, use its current private iCloud CalDAV URL and
your Apple Account email and app-specific password. Public subscription links
work without credentials. To use Radicale or another CalDAV server, set
`type = caldav`, provide the calendar's HTTP or HTTPS URL, and configure its
username and password. HTTPS is recommended: Basic authentication sends the
password in every request, so HTTP exposes credentials to anyone able to
observe the network traffic. CalDAV redirects are followed only when they use
the same origin. Section names after `calendar.` must be unique; `type`
identifies the backend (`icloud`, `caldav`, or `holiday`). Holiday sections use
`locale` instead of `url`; the previous single `[calendar]` section is still
accepted.

An HTTP 403 means iCloud refused access to that calendar. Check that the URL is
the current CalDAV URL for this account and that the account has permission to
access the calendar; a 403 is different from an authentication failure (401).

For iCloud, generate an app-specific password at
[account.apple.com](https://account.apple.com/) (two-factor authentication is
required); do not use your regular Apple Account password. `calendar.ini` is
ignored by git. The old `calendar.url` and
`calendar.auth.json` files are no longer read; remove them after moving their
values to `calendar.ini`. For iCloud, the server sends credentials only over
HTTPS to the configured `caldav.icloud.com` or
`p<number>-caldav.icloud.com` host, never to the browser. Generic CalDAV
credentials are sent only to the configured origin. It accepts public
subscription links copied from the calendar's **Public Calendar** sharing
option, as well as private CalDAV URLs hosted on iCloud.
Private CalDAV queries are limited to the visible calendar grid with a small
date padding. If a response still exceeds the 2 MiB limit, the error reports
the exact overage when iCloud provides its response size.

Run the focused tests with:

```sh
python3 -m unittest discover -s tests
```
