# agh-report

Hourly static reports, with a calendar, from the query log of [AdGuard Home](https://github.com/AdguardTeam/AdGuardHome). Same idea as AWStats.

This is an unofficial personal project and is not affiliated with AdGuard. ([日本語](README.md))

![Monthly page with the blocked total, calendar and daily chart](docs/screenshot-en.png)

(The numbers in the picture are made up.)

- **Opening a page never triggers any processing.** Only the timer does
- **Log lines are read once.** Daily totals are kept separately, so your history outlives AdGuard Home's log retention
- Browse by **year → month (calendar) → day → hour**
- Needs only Python 3.6 or later: no extra libraries, no database, no outside connections
- Reads the log and never changes it or your AdGuard Home settings

## Before you install

- **Do not expose it to the internet.** It is meant for your own network. [Here is why](#do-not-put-it-on-the-internet)
- **There is no login. If you need one, please set it up yourself.** See [Adding a login](#adding-a-login)
- There is no settings page either. Edit the files on the server
- Device names, IP addresses and allowed domains never appear. **Blocked names do**, so look through the pages before you share them at home. With `unknown = hide`, only names that have a label are listed
- The AdGuard Home query log must be enabled and written to a file
- Install it on the same server as AdGuard Home. Linux with systemd is assumed

## Install

```sh
sudo sh install.sh
sudo vi /etc/agh-report/agh-report.conf      # set lang = en

sudo systemctl start agh-report.service
sudo journalctl -u agh-report.service -n 20 --no-pager

sudo systemctl enable agh-report.timer agh-report-web.service
sudo systemctl restart agh-report.timer agh-report-web.service
```

By default the pages open only on the server itself. To open them from other devices, set `listen` under `[web]` to the server's LAN address and allow `port` in your firewall. If you use nginx or Apache, see [Using your own web server](#using-your-own-web-server).

To upgrade, run `sudo sh install.sh` again. It keeps `/etc/agh-report` and your recorded data.

## Using your own web server

There are two ways, and they treat the **bundled web service (`agh-report-web.service`) in opposite ways**.

| Setup | Bundled web service | `listen` |
|---|---|---|
| A. Your web server serves `/srv/agh-report` directly | **Stop it** | Not used |
| B. Your web server, on the same machine, acts as a reverse proxy | **Keep it running** | Leave at `127.0.0.1` |

For A, stop the bundled web service.

```sh
sudo systemctl disable --now agh-report-web.service
```

Running `install.sh` again does not start it once you have stopped it. The steps it prints at the end do include `agh-report-web.service`, so leave that name out.

For B, here is an example for Apache (needs `mod_proxy` and `mod_proxy_http`).

```apache
RedirectMatch ^/agh-report$ /agh-report/
<Location "/agh-report/">
    ProxyPass        http://127.0.0.1:8081/
    ProxyPassReverse http://127.0.0.1:8081/
</Location>
```

Links inside the pages stay within their own folder, so you can change `/agh-report/` to any path. If you get a 503 on a RHEL-based system, SELinux may be blocking the proxy. `sudo setsebool -P httpd_can_network_connect on` allows it.

## Adding a login

This tool only serves finished pages. If you need a login, use setup A or B above and add authentication, such as Basic authentication, in your web server. In the example for B, it goes inside `<Location>`.

- **Do not leave the bundled web service reachable from other devices.** Even with a login on your web server, the pages would stay **open without a login** on `port`. With A, stop the service. With B, set `listen` to `127.0.0.1`
- If you changed `listen` to the LAN address earlier, set it back to `127.0.0.1`, run `sudo systemctl restart agh-report-web.service`, and close `port` in your firewall
- Over plain HTTP, Basic authentication sends the password unencrypted. Use it together with HTTPS

## Do not put it on the internet

The pages are self-contained, so a copy of `/srv/agh-report` would work on any web server. Even so, **do not publish them**.

- **They show when you are away.** Hourly counts reveal when people are home and when they are travelling. An automatic hourly upload turns that into a near-live feed
- **They show what you use.** Blocked names hint at your apps, games and devices
- The pages carry `noindex`, but that is a request to search engines, not a lock. Anyone with the address can open them

If you only want to see them yourself from outside, connect to your home network through a VPN or add a login. To show them to others, wait a while and copy by hand only what you are happy to share.

## Files

| Path | Contents |
|---|---|
| `/opt/agh-report/` | Program, standard languages and labels. Overwritten on upgrade |
| `/etc/agh-report/agh-report.conf` | Settings |
| `/etc/agh-report/lang/` `labels/` | Your own languages and labels. They win over files of the same name |
| `/var/lib/agh-report/` | Daily totals. Back this up |
| `/srv/agh-report/` | Generated pages |

After you change settings, language or labels, the next run rebuilds every page.

## Add labels

Create `/etc/agh-report/labels/my.json` and put it first in `files`.

```json
{
  "Living room TV": ["example-tv.com"],
  "_hidden": ["do-not-show.example"]
}
```

```ini
[labels]
files = my.json, extra.json, companiesdb.json
```

- Labels match the end of a domain: `example.com` also covers `a.example.com`
- Files on the left win. Within one file, the longest match wins
- Each run prints the most frequent domains that still have no label
- Totals are stored under the original domain, so label changes also apply to past pages

Run `python3 tools/update-labels.py` to refresh `companiesdb.json`. This is the only time it contacts GitHub.

## Add a language

Copy `lang/en.json`, translate it, and set `lang` to its name. A file may contain only the texts you want to change, plus `"extends": "en"`.

## Goal for the total

```ini
[report]
goal = 65535
goal_reset = yes
```

`goal` adds a progress bar for the total, and the date it was reached. That day also gets a star in the calendar. With `goal_reset = yes`, the counter goes back to zero each time and starts the next lap. Only the display is reset; no records are deleted.

## How it counts

- A day runs from 0:00 to 23:59. AdGuard Home's dashboard uses periods such as the last 24 hours, so the numbers differ
- An entry counts as blocked when `IsFiltered` is true in the AdGuard Home log
- Blocked clients often retry, and every retry counts. One access may count twice, for IPv4 and IPv6
- AdGuard Home holds recent entries in memory before writing them. They appear in the next run

## License

- Program: MIT ([LICENSE](LICENSE))
- `labels/companiesdb.json`: CC BY-SA 4.0 ([NOTICE](NOTICE))
