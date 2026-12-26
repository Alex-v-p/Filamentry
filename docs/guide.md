# Setup guide

How to run Filamentry on your own server. The same text is in the app at `/guide`, which works
without signing in and without internet.

Commands are typed in a terminal on the server, in the Filamentry folder. The settings named here
are lines in the file `.env` in that folder; `.env.example` lists them all. After changing one, start
Filamentry again:

```
docker compose -f compose.yaml -f compose.lan.yaml --env-file .env up -d --build
```

`compose.lan.yaml` makes the app reachable on your home network, on port 4600 unless you set
`WEB_PORT`. Use `compose.dev.yaml` in its place to reach it on the server itself only.

<!-- section: https -->
## The secure address (https)

Filamentry signs you in only over https, except when you open it on the server itself as
`localhost`. Filamentry doesn't make certificates. Put your own https proxy in front of it, for
example the one of your router, NAS or VPN, and let it forward to port 4600 of the server.

1. The proxy must pass the original `Host` header on.
2. Set `FILAMENTRY_TRUSTED_PROXY` to the address of the proxy, so that waiting times after wrong
   passwords count per device.
3. Set `FILAMENTRY_HTTPS_ADDRESS` to your https address, such as `https://filamentry.example`.
   Whoever opens the app over http then gets a button to it.
4. Keep `FILAMENTRY_SESSION_COOKIE_SECURE=true`.

On a network that you trust completely you can set `FILAMENTRY_SESSION_COOKIE_SECURE=false` and use
http. Others on that network could then read what you send, and the app keeps saying so.

<!-- section: sign-in -->
## Setup code and signing in

The first time, Filamentry asks for a setup code. It is printed in the server log when Filamentry
starts for the first time:

```
docker compose logs api
```

Look for the line "One-time setup code to choose the password". The code works once. A restart
doesn't make a new one and doesn't print it again. If the line is gone, use the reset command below.

When you chose a code yourself with `FILAMENTRY_AUTH_SETUP_TOKEN`, use that one: nothing is printed.

A password has 10 to 200 characters. A browser stays signed in until 30 days without use, and at most
180 days.

<!-- section: reset -->
## Reset the password

Forgot your password? Run this on the server:

```
docker compose exec api python -m filamentry.auth.reset
```

It clears the old password at once, signs out every device and prints a new setup code. Then open
Filamentry and choose a new password with that code. Your library, settings and history stay the
same.

<!-- section: rights -->
## Folders and rights

Filamentry keeps its data in Docker volumes, which need nothing from you. When you point it at your
own folders instead, give them to user and group 10001, which Filamentry runs as:

- `FILAMENTRY_ORIGINALS_PATH`, `FILAMENTRY_DERIVED_PATH`, `FILAMENTRY_CACHE_PATH` and
  `FILAMENTRY_PICTURES_PATH`: Filamentry reads and writes them.
- `FILAMENTRY_WATCHED_PATH`: Filamentry only reads it, and never changes anything in it.

```
sudo chown -R 10001:10001 /path/to/your/folder
```

A disk or share that is connected inside the watched folder is looked after on its own. When it can't
be reached, is empty, is on another disk or is gone, Filamentry asks about that subfolder and checks
the rest as usual. Two limits: a share mounted from the same disk as the watched folder has no device
number of its own, so Filamentry can't notice that it is away, and its files count as missing after
two checks (the library keeps its own copies). And on XFS, FAT, exFAT and some network shares, a disk
that is swapped for another one with the same numbers isn't noticed.

<!-- section: printer -->
## Printer

Filamentry only watches a printer. It never starts, pauses, stops, moves or heats it, and sends it no
files and no settings.

The demo printer plays a recording. Its address is `FILAMENTRY_REPLAY_URL`.

The connection to the ELEGOO Centauri Carbon 2 is not yet tested on a real printer, and is off unless
you turn it on:

1. Set `FILAMENTRY_CC2_ENABLED=true`.
2. Set `FILAMENTRY_CC2_HOST` to the address of the printer in your home network.
3. Set `FILAMENTRY_CC2_ACCESS_CODE` to the access code that the printer shows. Keep it to yourself.
4. Start Filamentry again.

<!-- section: timezone -->
## Time zone

Set `FILAMENTRY_TIMEZONE` to your time zone, such as `Europe/Brussels`. The server uses it for days
and dates. In this version the screens always show times in Europe/Brussels.
