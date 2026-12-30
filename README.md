# Filamentry

A private, self-hosted 3D model library that also knows your filament, your print schedule and what your printer is doing. The printer connection is read-only.

- What it should do: [docs/handover](docs/handover/START-HERE.md)
- How it is put together: [docs/architecture](docs/architecture/README.md)
- Working on it: [CLAUDE.md](CLAUDE.md) and [docs/development](docs/development/containers.md)

## At the printer

Open **Library** to see the last printer report and the next plate. **Started**, **Done** and **Failed** record what you did. Filamentry never sends a command to the printer.

- **Log a print** works without a model. Check the suggested spool and estimate. A new log counts after your last weighing unless you enter an earlier time.
- Leave the spool blank to keep stock unchanged. Tap **Choose** in Filament to assign the grams later. You can undo a log or correction in Activity.
- **Print next** moves a build up the queue. **Add to queue** keeps it for later. Planner shows what is ready and what needs a slice, a fit check or filament. **Remove retry** keeps the original failure and its filament use.
- **Add a spool** can save just a code. **Weigh** records a weight. Applying measured use and confirming a print are separate choices.
- **Add files** saves originals while you browse. Keep the tab open until transfers finish. After an interruption, **Finish received files** keeps the files already stored together for Undo.

See the [guide](docs/guide.md) for corrections, late spool changes and setup.

## Install and first use

Commands are typed in a terminal on the server, in the Filamentry folder. More detail, also on passwords, backups and folders, is in the [setup guide](docs/guide.md), which the app shows at `/guide`.

### What you need

- A Linux server with Docker Engine 25 or newer and the Docker Compose plugin. Your own user must be able to run `docker` without `sudo`.
- `git` and `bash`. The backup scripts also use `flock`, `setsid`, `sha256sum` and `tar`, which most Linux systems have.
- Internet for the first start, which downloads and builds everything.

Filamentry works without a printer and without AI.

### Just look around first

```bash
./scripts/up-dev
```

Open http://localhost:4600 on the same computer. The setup code is shown by this command among its other lines. Enter the setup code and choose a password. You can then load sample models, spools and a simulated printer from Settings. All of it is made up.

This is the development version with a known database password. Do not use it for real. It keeps its data in the same place as a real installation in this folder, so before you install for real, throw the demo away. **This deletes all data of this Filamentry:**

```bash
docker compose --profile demo down --volumes
```

### Settings

```bash
cp .env.example .env
chmod 600 .env
```

`.env.example` is meant for the demo. For real use, change these lines in `.env` (if `up-dev` already made the file, change that one):

- `POSTGRES_PASSWORD`: a long password of your own, for example the output of `openssl rand -hex 24`. Use letters and digits only. Set it before the first real start: changing it later does not change the password of the database.
- `FILAMENTRY_SESSION_COOKIE_SECURE=true`. Signing in then works over https, and on the server itself at `http://localhost:4600`.
- `FILAMENTRY_AUTH_SETUP_TOKEN`: leave it empty.
- `FILAMENTRY_HTTPS_ADDRESS` and `FILAMENTRY_TRUSTED_PROXY`: see "Other devices" below.
- `FILAMENTRY_AI_DISPLAY_NAME` and the other AI lines can stay. AI is off.

Keep `.env` to yourself and out of Git.

### Start it

The folder for backups must exist first. Then choose one of the two commands:

```bash
./scripts/make-backups-folder

# Reachable from this server only (also right when your https proxy runs on this server):
docker compose -f compose.yaml -f compose.dev.yaml --env-file .env up -d --build --wait

# Reachable on your home network, for an https proxy on another device:
docker compose -f compose.yaml -f compose.lan.yaml --env-file .env up -d --build --wait
```

The command ends when everything runs. `compose.yaml` alone opens no port, so always add one of the other two files. The app is on port 4600 (`WEB_PORT`). `compose.dev.yaml` also opens the API on port 8600 (`API_PORT`), on the server only. Never open Filamentry to the internet.

### Setup code and password

```bash
docker compose logs api | grep "setup code"
```

Open http://localhost:4600 on the server, or your https address, type that code and choose a password of 10 to 200 characters. The code works once and is printed only when it is made. If you can't find it, or forgot your password, this prints a new one and keeps your data:

```bash
docker compose exec api python -m filamentry.auth.reset
```

### Other devices (HTTPS)

Filamentry makes no certificates. Put your own https proxy in front of it (of your router, NAS or VPN, or one on the server) and let it forward to port 4600. It must pass the original `Host` header on. Then set in `.env`:

- `FILAMENTRY_HTTPS_ADDRESS=https://filamentry.example` (your own address).
- `FILAMENTRY_TRUSTED_PROXY`: the address of the proxy as Filamentry sees it. For a proxy on another device that is usually its address in your network. For a proxy on the server itself it is the address of the Docker network, which this prints: `docker network inspect filamentry_default --format '{{(index .IPAM.Config 0).Gateway}}'`

Start again with the same command as above. Without the right proxy address the app still works, but the waiting time after wrong passwords counts for all devices together.

### Your folder with model files

You can upload files in the app. To have new files picked up from a folder, set `FILAMENTRY_WATCHED_PATH` to a full path such as `/path/to/models`, and start again. The folder must exist, and user 10001 (which Filamentry runs as) must be able to read it, for example after `chmod -R o+rX /path/to/models`. Filamentry never changes or deletes anything in it.

In the app, open `/folders` and choose "Watch a folder". Choose the entire model folder to include files directly in `/path/to/models`, or select a subfolder.

### Printer

Filamentry only watches a printer: it cannot start, pause, stop, heat or send files. The link to the ELEGOO Centauri Carbon 2 is **off by default and has not been tested on a real printer**. To try it, set `FILAMENTRY_CC2_ENABLED=true`, `FILAMENTRY_CC2_HOST` and `FILAMENTRY_CC2_ACCESS_CODE` in `.env`, and start again.

### Demo data

Load or remove sample data in Settings after setup. The simulated printer only runs when you add `--profile demo` to the start command, before `up`.

### Backup and restore

```bash
./scripts/backup
./scripts/restore 2026-01-15-0300
```

Both need Filamentry to be running. A backup is a new folder in `backups` (or `FILAMENTRY_BACKUPS_PATH`) with the database, your original files and the kept pictures. It does not contain `.env`: copy the backup **and** `.env` to another disk. A restore takes the name of such a folder, replaces everything, and asks before it does. See [the guide](docs/guide.md) for a nightly backup and moving to a new server.

### Update

Back up first, then get the new version and start again with your own start command:

```bash
./scripts/backup
git pull
docker compose -f compose.yaml -f compose.lan.yaml --env-file .env up -d --build --wait
```

The database is upgraded by itself. Compare `.env.example` for new settings. To stop Filamentry and keep your data, run `docker compose --profile demo down`. Never add `--volumes` unless you want to delete everything.
