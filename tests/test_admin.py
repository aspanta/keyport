"""Run the admin parser and queries against an isolated SQLite database."""
from datetime import datetime
from pathlib import Path
import runpy
import sqlite3
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[1]
STAMP = "2026-12-01 12:34:56"
IPV6 = "2001:db8:ffff:ffff:ffff:ffff:ffff:ffff"


@pytest.fixture
def admin():
    return runpy.run_path(str(ROOT / "server/bin/keyport"))["main"].__globals__


@pytest.fixture
def database():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE scopes (id, name, state, lock_on_source_mismatch, created_at, updated_at);
        CREATE TABLE credentials (scope_id, id, created_at);
        CREATE TABLE sources (scope_id, source, created_at);
        CREATE TABLE keys (scope_id, keyname, created_at, updated_at);
        CREATE TABLE audit (scope_id, id, created_at, source, method, keyname, result);
        INSERT INTO scopes VALUES (1, 'media', 'ACTIVE', 1, '2026-12-01 12:34:56', NULL);
    """)
    yield db
    db.close()


@pytest.fixture
def cli(admin, database, monkeypatch, capsys):
    connection = MagicMock()
    cursor = connection.__enter__.return_value.cursor.return_value.__enter__.return_value

    def execute(sql, params=()):
        values = [str(p) if isinstance(p, datetime) else p for p in params]
        result = database.execute(sql.replace("%s", "?"), values)
        cursor.fetchall.side_effect = result.fetchall
        cursor.fetchone.side_effect = result.fetchone

    cursor.execute.side_effect = execute
    monkeypatch.setitem(admin, "get_db", lambda: connection)

    def run(*args):
        monkeypatch.setattr("sys.argv", ["keyport", *args])
        admin["main"]()
        output = capsys.readouterr().out
        assert all(line == line.rstrip() for line in output.splitlines())
        return output

    return run


def test_utc_connection_and_display(admin, monkeypatch):
    connect = MagicMock()
    monkeypatch.setattr(admin["pymysql"], "connect", connect)
    monkeypatch.setitem(admin, "load_config", lambda: dict(DB_SOCKET="", DB_USER="", DB_NAME="", DB_PASSWORD=""))
    admin["get_db"]()
    assert connect.call_args.kwargs["init_command"] == "SET time_zone = '+00:00'"
    assert admin["format_value"](datetime(2026, 12, 1, 12, 34, 56, 789)) == STAMP


def add_events(db, events):
    db.executemany("INSERT INTO audit VALUES (1, ?, ?, '127.0.0.1', 'GET', NULL, 'OK')", events)


def ids(output):
    return [int(line.split()[0]) for line in output.splitlines()[2:]]


def test_default_page_and_stable_ties(database, cli):
    add_events(database, [(i, STAMP) for i in range(103, 0, -1)])
    database.execute("INSERT INTO audit VALUES (2, 104, ?, '::1', 'GET', NULL, 'OK')", (STAMP,))
    assert ids(cli("audit", "media")) == list(range(4, 104))
    assert ids(cli("audit", "media", "--offset", "100")) == [1, 2, 3]
    assert ids(cli("audit", "media", "--limit", "2")) == [102, 103]
    assert cli("audit", "media", "--offset", "103") == "(none)\n"


def test_filter_before_pagination_and_utc_boundaries(database, cli):
    add_events(database, [
        (90, "2026-11-30 23:59:59"), (8, "2026-12-01 00:00:00"),
        (5, STAMP), (2, STAMP), (4, "2026-12-01 23:59:59"), (1, "2026-12-02 00:00:00"),
    ])
    day = ["--since", "2026-12-01", "--until", "2026-12-01"]
    assert ids(cli("audit", "media", *day)) == [8, 2, 5, 4]
    assert ids(cli("audit", "media", *day, "--limit", "2", "--offset", "1")) == [2, 5]
    assert ids(cli("audit", "media", "--since", "2026-12-01T14:34:56+02:00",
                   "--until", "2026-12-01T07:34:56-05:00")) == [2, 5]
    assert ids(cli("audit", "media", "--since", STAMP, "--until", "2026-12-01T12:34:56Z")) == [2, 5]
    assert ids(cli("audit", "media", "--since", "2026-12-01T12:34:56.5Z")) == [4, 1]
    assert ids(cli("audit", "media", "--until", "2026-12-01T01:00:00+01:00")) == [90, 8]
    assert cli("audit", "media", "--since", "2027-01-01") == "(none)\n"


@pytest.mark.parametrize("options", [
    ["--limit", "0"], ["--limit", "-1"], ["--limit", "1.5"], ["--offset", "-1"],
    ["--offset", "1_0"], ["--offset", str(2**64)], ["--limit"], ["--unknown"],
    ["--since", "2026-02-29"], ["--until", "yesterday"], ["--until", "2026-01-01T25:00"],
    ["--since", "2026-02-05T04:00+00:60"], ["--since", "2026-01-02", "--until", "2026-01-01"],
    ["--since", "2026-12-01T02:00Z", "--until", "2026-12-01T03:00+02:00"],
])
def test_invalid_options_before_connect(admin, monkeypatch, capsys, options):
    monkeypatch.setitem(admin, "get_db", lambda: pytest.fail("connected"))
    monkeypatch.setattr("sys.argv", ["keyport", "audit", "media", *options])
    with pytest.raises(SystemExit) as error:
        admin["main"]()
    assert error.value.code == 2
    assert "error:" in capsys.readouterr().err.lower()


def test_exact_tables(database, cli):
    database.executemany("INSERT INTO credentials VALUES (1, ?, ?)", [(9, STAMP), (103, STAMP)])
    database.execute("INSERT INTO sources VALUES (1, ?, ?)", (IPV6, STAMP))
    database.execute("INSERT INTO sources VALUES (1, '::1', ?)", (STAMP,))
    key = "k" * 64
    database.execute("INSERT INTO keys VALUES (1, ?, ?, NULL)", (key, STAMP))
    creds = f" ID  CREATED\n---  -------------------\n  9  {STAMP}\n103  {STAMP}\n"
    assert cli("credential", "list", "media") == creds
    assert cli("source", "list", "media") == (
        f"{'SOURCE':<{len(IPV6)}}  CREATED\n{'-' * len(IPV6)}  -------------------\n"
        f"{IPV6}  {STAMP}\n{'::1':<{len(IPV6)}}  {STAMP}\n"
    )
    assert cli("scope", "show", "media") == (
        "Name:                     media\nState:                    ACTIVE\n"
        "Lock on source mismatch:  on\nCreated:                  2026-12-01 12:34:56\n"
        "Updated:                  -\n"
        f"\nSources:\n\nSOURCE\n{'-' * len(IPV6)}\n{IPV6}\n::1\n"
        f"\nCredentials:\n\n{creds}\nKeys:\n\n"
        f"{'NAME':<64}  CREATED              UPDATED\n{'-' * 64}  -------------------  -------\n"
        f"{key}  {STAMP}  -\n"
    )
    scope = "s" * 64
    database.execute("UPDATE scopes SET name=?, lock_on_source_mismatch=0", (scope,))
    assert cli("scope", "list") == (
        f"{'NAME':<64}  STATE   LOCK-ON-SOURCE-MISMATCH  CREATED\n"
        f"{'-' * 64}  ------  -----------------------  -------------------\n"
        f"{scope}  ACTIVE  {'off':<23}  {STAMP}\n"
    )


def test_audit_table(database, cli):
    add_events(database, [(9, STAMP)])
    database.execute("INSERT INTO audit VALUES (1, 101, ?, ?, 'DELETE', ?, 'OK')", (STAMP, IPV6, 'k' * 64))
    assert cli("audit", "media") == (
        f" ID  TIME                 {'SOURCE':<{len(IPV6)}}  METHOD  {'KEY':<64}  RESULT\n"
        f"---  -------------------  {'-' * len(IPV6)}  ------  {'-' * 64}  ------\n"
        f"  9  {STAMP}  {'127.0.0.1':<{len(IPV6)}}  GET     {'-':<64}  OK\n"
        f"101  {STAMP}  {IPV6}  DELETE  {'k' * 64}  OK\n"
    )


def test_empty_results(database, cli):
    for args in [("credential", "list"), ("source", "list"), ("audit",)]:
        assert cli(*args, "media") == "(none)\n"
    assert cli("scope", "show", "media").count("\n(none)\n") == 3
    database.execute("DELETE FROM scopes")
    assert cli("scope", "list") == "(none)\n"
