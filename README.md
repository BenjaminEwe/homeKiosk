# homeKiosk

A small, dependency-free calendar kiosk for Debian devices. It serves a static
monthly calendar page and imports events from a public Apple iCloud calendar
subscription link. The server uses Python's standard library; no virtual
environment or package installation is required.

## Run

Install the kiosk browser and compositor (`chromium` and `cage`) along with
Python 3, then start the page:

```sh
python3 server.py
```

In another terminal, launch Chromium in Cage:

```sh
cage -- chromium --kiosk http://127.0.0.1:8000
```

Paste a public iCloud calendar subscription link into the page. The link is
saved in the browser on that device and loaded automatically next time. The
server accepts HTTPS links hosted on `*.icloud.com` and does not expose a proxy
for other hosts.

Run the focused tests with:

```sh
python3 -m unittest discover -s tests
```
