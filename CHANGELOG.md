# Changelog

## 1.6.0

- Keyport stays running when MariaDB stops or restarts. Database-dependent
  requests fail closed with HTTP 503 during an outage and resume automatically
  when MariaDB returns.
- The server updater deploys the reference systemd unit with the application
  and restores it during rollback. For the first upgrade from 1.5.0 or earlier,
  [run the current updater directly](docs/installation.md#installing-the-updater).
- `keyport audit` now displays the latest 100 records oldest first. Use
  `--since`, `--until`, `--limit` and `--offset` to filter or page through history.
- Administrative tables align columns dynamically and display timestamps in UTC.
  Client output, the HTTP API and the database schema are unchanged.
