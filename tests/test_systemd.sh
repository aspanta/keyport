#!/bin/bash
# Integration test for a disposable GitHub-hosted Ubuntu runner only.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted ]]
[[ ! -e /opt/keyport && ! -e /etc/systemd/system/keyport.service ]]

sudo systemctl start mariadb
sudo useradd --system --home-dir /var/lib/keyport --shell /usr/sbin/nologin keyport
sudo install -d -o keyport -g keyport /var/lib/keyport
sudo install -d /opt/keyport/app /opt/keyport/bin
sudo python3 -m venv /opt/keyport/venv
sudo /opt/keyport/venv/bin/pip install Flask PyMySQL gunicorn
sudo install -m 0644 server/app/app.py /opt/keyport/app/
sudo install -m 0755 server/bin/keyport /opt/keyport/bin/
sudo install -o root -g keyport -m 0640 server/config/keyport.conf.example /opt/keyport/keyport.conf
password="$(openssl rand -hex 24)"
sudo sed -i "s/CHANGE_ME/${password}/" /opt/keyport/keyport.conf
sudo mariadb <<SQL
CREATE DATABASE keyport;
CREATE USER 'keyport'@'localhost' IDENTIFIED BY '${password}';
GRANT ALL ON keyport.* TO 'keyport'@'localhost';
SQL
sudo mariadb keyport < server/sql/schema.sql

sudo install -m 0644 server/config/keyport.service /etc/systemd/system/keyport.service
sudo systemctl daemon-reload
sudo systemctl enable --now keyport
trap 'sudo journalctl --no-pager -u keyport -n 50' ERR

base=http://127.0.0.1:8000
ready() {
    curl -fsS --retry 10 --retry-delay 1 --retry-all-errors "${base}/ready"
}
ready
invocation="$(systemctl show -p InvocationID --value keyport)"
[[ -n "${invocation}" ]]
admin=/opt/keyport/bin/keyport
sudo "${admin}" scope add media
sudo "${admin}" source add media 127.0.0.1
token="$(sudo "${admin}" credential add media | sed -n 's/^API key: //p')"
auth="Authorization: Bearer ${token}"
url="${base}/key/media/example"
curl -fsS -H "${auth}" --json '{"key":"test-value"}' "${url}"

sudo systemctl stop mariadb
systemctl is-active --quiet keyport
curl -fsS "${base}/health"
for endpoint in "${base}/ready" "${url}"; do
    [[ "$(curl -sS -o /dev/null -w '%{http_code}' -H "${auth}" "${endpoint}")" == 503 ]]
done

for action in start restart; do
    sudo systemctl "${action}" mariadb
    ready
    [[ "$(systemctl show -p InvocationID --value keyport)" == "${invocation}" ]]
    curl -fsS -H "${auth}" "${url}" | python3 -c 'import json,sys; assert json.load(sys.stdin) == {"key":"test-value"}'
done
sudo "${admin}" audit media --limit 2 --offset 1 | grep -Eq 'POST +example +OK$'
