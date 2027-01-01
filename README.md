# homeKiosk

homeKiosk is a full-screen calendar for displays and kiosks. It shows the
current week with nearby weeks and combines events from Apple iCloud, CalDAV,
and public holiday calendars.

It uses only Python's standard library for the server and plain browser
technology for the interface. A virtual environment or JavaScript build tools
are not required.

## Run Locally

Python 3 is the only requirement.

**Windows:**

```powershell
py server.py
```

**Debian/Linux:**

```sh
python3 server.py
```

Then open <http://127.0.0.1:8000>.

## Configure Calendars

Create `calendar.ini` beside `server.py`. You can add multiple calendar
sections and mix calendar types.

```ini
[calendar.personal]
type = icloud
url = https://p107-caldav.icloud.com/private-calendar-url
username = you@example.com
password = app-specific-password

[calendar.family]
type = caldav
url = https://calendar.example.com/family/
username = your-username
password = your-password
color = blue

[calendar.holidays]
type = holiday
locale = danish
language = da
color = yellow

[settings]
locale = da-DK
refresh-rate = 5
dark-mode = false
show-week-numbers = true
kiosk-scale-factor = 1.0
```

Calendar types:

- `icloud`: an iCloud private CalDAV URL or public calendar subscription.
- `caldav`: a CalDAV server such as Radicale.
- `holiday`: Google public holidays. Use `locale` for the region and
  `language` for the holiday names.

Use an app-specific password for private iCloud calendars, not your regular
Apple Account password. `calendar.ini` is ignored by Git and should not be
committed.

Optional `[settings]` values:

| Setting | Description | Default |
| --- | --- | --- |
| `refresh-rate` | Refresh calendar data every N minutes; `0` disables refreshing | `0` |
| `update-interval-minutes` | Check for kiosk updates every N minutes; `0` disables updates | `0` |
| `locale` | Language tag for weekday and month names, such as `de-DE` or `da-DK` | Browser locale |
| `dark-mode` | Use the dark color scheme | `false` |
| `show-week-numbers` | Show ISO week numbers | `true` |
| `strip-person-prefixes` | Replace configured person prefixes with emojis | `true` |
| `kiosk-scale-factor` | Scale the display in kiosk deployments (for example, `1.2` for 120%). Hide weeks only when stacked event bars need more room, in this order: previous week, two weeks ahead, then one week ahead. Keep the current week even if it remains crowded. | `1.0` |

You can also configure people and birthdays:

```ini
[person.sara]
color = pink
emoji = 🌸
prefixes = Sara, S
birthday = 2007-01-16
```

Enable person matching on the calendar that should use it:

```ini
[calendar.personal]
type = icloud
url = https://p107-caldav.icloud.com/private-calendar-url
username = you@example.com
password = app-specific-password
match-people = true
```

Colors may be CSS color names or hex values. A birthday is shown in the
calendar on its matching date, with the person's age for that year.

## Bin Days

Configure bin collections in `calendar.ini`; the kiosk UI stays read-only.
Each `[bin_day.NAME]` section defines a type and the weekday it appears on.
The section name supplies a display name if `name` is omitted.

```ini
[bin_day.general]
name = General waste
emoji = 🗑️
color = #64748b
weekday = Monday
frequency = weekly

[bin_day.recycling]
emoji = ♻️
color = #3f8f6b
weekday = Thursday
frequency = evens
```

`emoji` and `color` are optional; they default to a trash-bin icon and slate
color. `frequency` can be `weekly`, `odds`, or `evens`; the latter two match
odd- or even-numbered ISO weeks. No start date is needed. Small colored icons
mark matching dates, including past dates, without adding bin days to the event
list.

## Preview With Mock Events

Start the kiosk using generated events without accessing `calendar.ini` or
network calendars:

**Windows:**

```powershell
py server.py --mock --port 8001
```

**Debian/Linux:**

```sh
python3 server.py --mock --port 8001
```

Open <http://127.0.0.1:8001>.

## Debian Kiosk Setup

On a Debian machine with a physical display, first configure `calendar.ini`.
Then run the installer from the project directory:

```sh
sudo bash ./scripts/setup-debian-kiosk.sh
```

The installer uses the account that invoked `sudo`; to select an account
explicitly:

```sh
sudo bash ./scripts/setup-debian-kiosk.sh ACCOUNT
```

It installs Python, Chromium, Cage, and the emoji font, then configures
autostart for tty1. Reboot after setup.

Useful status and log commands:

```sh
sudo systemctl status homekiosk-server.service
sudo journalctl -u homekiosk-server.service
sudo systemctl status homekiosk-updater.service
```

Set `update-interval-minutes = 0` in `[settings]` to disable automatic updates.

## Tests

Run the test suite from the repository root:

**Windows:**

```powershell
py -m unittest discover -s tests
```

**Debian/Linux:**

```sh
python3 -m unittest discover -s tests
```

---

This project was vibe-coded with GitHub Copilot.
