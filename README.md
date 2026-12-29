# Keyport

Keyport is a small key-release service for unattended systems that need to
retrieve encrypted key material from a remote server.

Keyport stores opaque values. It does not know what a stored value represents
and does not perform client-side decryption. In the reference client,
automation key material is encrypted locally before upload. The Key Encryption
Key (KEK) remains on the client and is never sent to Keyport.

## Design goals

- Small and auditable server-side implementation
- No plaintext automation keys on the Keyport server
- No client KEK on the Keyport server
- Independent security scopes
- Per-scope API credentials
- Per-scope IPv4/IPv6 source allow-lists
- Optional automatic scope locking on source mismatch
- Fail-closed audit logging for key operations
- Minimal externally exposed attack surface
- Simple local administration CLI
- Client-side authenticated encryption

## Reference architecture

```text
Client
  |
  | AES-256-GCM encryption/decryption
  | KEK remains local
  |
  +---- HTTPS ----> nginx :443
                       |
                       +---- loopback ----> Gunicorn/Flask :8000
                                                |
                                                +---- Unix socket ----> MariaDB
```

The reference server deployment also uses Fail2ban and a hardened systemd
service.

## Repository layout

```text
keyport/
├── .github/
│   └── workflows/
│       └── tests.yml
├── server/
│   ├── app/
│   │   └── app.py
│   ├── bin/
│   │   ├── keyport
│   │   └── keyport-update
│   ├── config/
│   └── sql/
│       ├── migrations/
│       └── schema.sql
├── clients/
│   ├── linux/
│   │   ├── bin/
│   │   │   ├── keyport-client
│   │   │   └── keyport-client-update
│   │   ├── keyport-client-install
│   │   ├── keyport-client.conf.example
│   │   └── README.md
│   └── windows/
│       ├── bin/
│       │   ├── keyport-client.cmd
│       │   ├── keyport-client.ps1
│       │   ├── keyport-client-update.cmd
│       │   └── keyport-client-update.ps1
│       ├── keyport-client-install.ps1
│       ├── keyport-client.conf.example
│       └── README.md
├── docs/
│   ├── api.md
│   ├── architecture.md
│   ├── cli.md
│   ├── installation.md
│   └── security.md
├── tests/
├── VERSION
└── README.md
```

## Server

The Keyport server provides authenticated storage of opaque values organized
into security scopes.

Key operations use:

```text
/key/{scope}
/key/{scope}/{keyname}
```

with Bearer authentication.

- `GET /key/{scope}` lists key names in the scope.
- `GET /key/{scope}/{keyname}` retrieves an opaque value.
- `POST` creates or replaces an opaque value. A scope may contain at most 1000 keys.
- `DELETE` removes an opaque value.

See [HTTP API](docs/api.md).

### Example

Create a scope:

```bash
keyport scope add myserver
```

Add the client's source IP:

```bash
keyport source add myserver 203.0.113.10
```

Create a credential:

```bash
keyport credential add myserver
```

Delete the scope:

```bash
keyport scope delete myserver
```

## Server updates

An existing Keyport server can be updated from the `main` branch with the
server updater.

For the first upgrade from 1.5.0 or earlier, [bootstrap the current
updater](docs/installation.md#installing-the-updater) so it installs the
revised systemd unit. For subsequent upgrades, run

```bash
sudo keyport-update
```

The updater downloads the current repository snapshot, validates it, applies
pending database migrations, replaces the deployed `app/` and `bin/` trees,
installs the reference systemd unit, restarts Keyport, and verifies local database/schema readiness.

The updater attempts to restore application files and the unit after deployment errors,
including partial replacement, startup failure, or readiness failure. Recovery
backups are retained if restoration fails. Database migrations are not automatically rolled back.

The updater leaves `keyport.conf`, systemd drop-ins, nginx, Fail2ban and TLS
configuration alone. Keep local systemd overrides in drop-ins.

See [Server installation and updating](docs/installation.md).

## Clients

The Linux and Windows clients encrypt and decrypt key material locally using
AES-256-GCM and use the same encrypted value format.

The client provides:

```text
keyport-client
├── list
├── get <keyname>
├── push [<keyname>]
├── create <keyname> [--length N] [--push]
├── delete <keyname>
└── kek
    └── generate
```

`push` and `get` are binary-safe. The client never sends its KEK to the
Keyport server.

### Example

Store a key:

```bash
printf '%s' 'my-secret-key' | keyport-client push mykey
```

Retrieve the key:

```bash
keyport-client get mykey
```

List keys in the configured scope:

```bash
keyport-client list
```

Delete the key:

```bash
keyport-client delete mykey
```

Installation and platform-specific configuration are documented separately:

- [Linux client (Debian-based OS and DSM)](clients/linux/README.md)
- [Windows client](clients/windows/README.md)

## Administration

Server administration is performed locally with the `keyport` CLI.

```bash
keyport scope list
keyport scope show example
keyport source list example
keyport source add example 203.0.113.10
keyport credential list example
keyport credential add example
```

See [Administration CLI](docs/cli.md).

## Security model

The design separates:

- the plaintext automation key
- the encrypted value stored by Keyport
- the API credential
- the client-side KEK
- an independent offline recovery credential

The API credential authorizes access to a scope but is not sufficient to
decrypt correctly client-encrypted values. The KEK remains on the client.

Compromise of the Keyport database alone should therefore not reveal plaintext
automation key material when client-side encryption and the KEK remain secure.

Keyport is not intended to replace an independent recovery mechanism for
encrypted data.

See [Security](docs/security.md).

## How-to guides

Practical deployment and integration guides are available in [howto/](howto/).

- [LUKS2 + LVM Auto-Unlock with Keyport](howto/luks-lvm-auto-unlock.md)

## Documentation

- [Architecture](docs/architecture.md)
- [HTTP API](docs/api.md)
- [Administration CLI](docs/cli.md)
- [Server installation and updating](docs/installation.md)
- [Security](docs/security.md)
- [Linux client (Debian-based OS and DSM)](clients/linux/README.md)

## License

Copyright 2026 Aspanta Limited.

Licensed under the Apache License, Version 2.0. See [LICENSE](LICENSE) for
details.

## Installed version

See the [changelog](CHANGELOG.md) for release notes.

All CLI commands support `-h` / `--help` and `-v` / `--version`, including both
updaters and the Linux/Windows clients. The server's `/health` and local
`/ready` responses also include `version` and `commit`.

The release comes from `VERSION`. Installers/updaters pin downloads to one
commit and generate `build-info.json`: inside `app/` on the server, at the
installation root for clients. Metadata rolls back with the code. Legacy
installations without metadata report `unknown`.

## Scope audit

On the server, `keyport audit <scope>` displays the latest 100 records in
chronological order, with the newest last. [Filter by UTC date or timestamp
and page through older records](docs/cli.md#audit) with `--since`, `--until`,
`--limit` and `--offset`. The command uses the local database configuration.
Client credentials do not grant audit access.

Clients accept `push <keyname>` without a pipe to prompt for a hidden password,
or `push` to prompt for both the key name and password. Piped input stays binary-safe.
