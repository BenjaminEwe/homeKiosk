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
and does not read `calendar.url` or `calendar.auth.json`, or contact iCloud. Use
`Ctrl+C` in that terminal to stop it. Omitting `--mock` continues to use your
configured calendar.

For the kiosk setup, install Chromium and Cage, then launch Chromium with:

```sh
cage -- chromium --kiosk http://127.0.0.1:8000
```

Create a `calendar.url` file alongside `server.py` and put the iCloud calendar
URL on its own line. Public subscription links work without credentials. For a
private CalDAV calendar, create `calendar.auth.json` alongside it:

```json
{
  "username": "your Apple Account email",
  "app_specific_password": "xxxx-xxxx-xxxx-xxxx"
}
```

Generate an app-specific password at [account.apple.com](https://account.apple.com/)
(two-factor authentication is required); do not use your regular Apple Account
password. Both local config files are ignored by git. The server sends these
credentials only over HTTPS to the configured `caldav.icloud.com` or
`p<number>-caldav.icloud.com` host, never to the browser. It accepts public
subscription links copied from the calendar's **Public Calendar** sharing
option, as well as private CalDAV URLs hosted on iCloud.
Private CalDAV queries are limited to the visible calendar grid with a small
date padding. If a response still exceeds the 2 MiB limit, the error reports
the exact overage when iCloud provides its response size.

Run the focused tests with:

```sh
python3 -m unittest discover -s tests
```
