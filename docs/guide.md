# Setup guide

How to run Filamentry on your own server. The same text is in the app at `/guide`, which works
without signing in and without internet.

Commands are typed in a terminal on the server, in the Filamentry folder. The settings named here
are lines in the file `.env` in that folder; `.env.example` lists them all. After changing one, start
Filamentry again:

```
docker compose -f compose.yaml -f compose.lan.yaml --env-file .env up -d --build --wait
```

`compose.lan.yaml` makes the app reachable on your home network, on port 4600 unless you set
`WEB_PORT`. Use `compose.dev.yaml` in its place to reach it on the server itself only.

Before the very first start, make the folder for backups. Otherwise Docker makes it, and then you
can't write in it:

```
./scripts/make-backups-folder
```

<!-- section: https -->
## The secure address (https)

Filamentry signs you in only over https, except when you open it on the server itself as
`localhost`. Filamentry doesn't make certificates. Put your own https proxy in front of it, for
example the one of your router, NAS or VPN, and let it forward to port 4600 of the server.

If the proxy runs on the server itself, start with `compose.dev.yaml` in place of `compose.lan.yaml`.

1. The proxy must pass the original `Host` header on.
2. Set `FILAMENTRY_TRUSTED_PROXY` to the address of the proxy as Filamentry sees it, so that waiting
   times after wrong passwords count per device. For a proxy on the server itself that is the address
   of the Docker network, which this prints:
   `docker network inspect filamentry_default --format '{{(index .IPAM.Config 0).Gateway}}'`
3. Set `FILAMENTRY_HTTPS_ADDRESS` to your https address, such as `https://filamentry.example`.
   Whoever opens the app over http then gets a button to it.
4. Set `FILAMENTRY_SESSION_COOKIE_SECURE=true`. A file copied from `.env.example` says `false`,
   which is for the demo only.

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

<!-- section: quick -->
## At the printer

Open Library without a filter. Check the last report time before relying on the printer status.
You can record a print even when the printer is offline.

Choose Add files to save originals. You can browse while they upload. Keep the tab open until the
last transfer finishes. Show files lists the names and any refusals for that batch. Review later
hides the receipt. After an interruption, choose Finish received files to keep the files that
arrived together for Undo. Select the missing files again and replace any refused files. You can
sort the files and describe their plates later. A ZIP is saved as one archive. Its contents are
not added separately.

On a model, use Print next to move it up the queue or Add to queue to keep it for later.
Planner shows which plates are ready and what each waiting plate needs. The forecast does
not reserve filament. Accept a schedule to reserve it.

Start the machine yourself. Tap Started on the plate and then Done or Failed when it finishes.
A failed queued plate gets another try. Tap Some pieces worked to enter the good count.
Remove retry keeps the original failure and its filament use. Undo on the print takes back
the failure and any unstarted retry. For a separate copy, use Log a print on the model.
That print leaves the queued copy alone. Log a print also works without a name or model.

Leave grams blank if you do not know them. Zero means you used none. An estimate has an
≈ sign. Tap the grams on a saved print to correct them. Undo restores the previous entry.
When an older print has missing piece counts, open the print to enter what came out.
You can also give an unnamed print a name. Activity offers Undo on the latest log or
correction. Choose Show sign-ins to include sign-ins in the list.

Log a print suggests the reserved spool first, then a matching loaded spool, the last
matching spool used for this model or the only matching spool. Check the name and estimate
before saving. If you leave the spool unknown, stock stays unchanged. Open Filament and
tap Choose to assign the grams later. A printer report can still hold spools in its slots.

A print you log now counts after the last weighing. Tap Change beside the weighing time
to enter an earlier print time. If you weighed during the print, enter only the grams used
afterward. Leaving that field blank keeps the whole amount you already recorded.

Choose Add a spool and then Add spool to save just the code. Use Print a label to mark it. Add the material, colour and
empty spool weight when you know them. Under Weigh, enter the scale reading including the
spool and tap Save weight. With a known empty weight, 600 g on the scale minus 200 g empty
leaves 400 g of filament. Applying measured use to a print leaves its result for you to confirm.

If you changed a spool earlier, open its slot and enter when it went in. Review the affected
prints when you are ready. Keep a print on the original spool or move its grams to the new one.
You can undo the move in Activity.

<!-- section: reset -->
## Reset the password

Forgot your password? Run this on the server:

```
docker compose exec api python -m filamentry.auth.reset
```

It clears the old password at once, signs out every device and prints a new setup code. Then open
Filamentry and choose a new password with that code. Your library, settings and history stay the
same.

<!-- section: backup -->
## Backup

Run this on the server, in the Filamentry folder:

```
./scripts/backup
```

It makes a folder in `backups`, named by date and time, such as `2026-01-15-0300`. Filamentry goes on
meanwhile; what you change after the start is in the next backup. The page "Storage and backup" shows
within a minute how it went, and why when it failed.

In a backup: the database, your original files, and the pictures of alerts, trials and prints. Not in
it: the installation settings, who is signed in, previews and the cache. Previews are made again.

1. Copy the new folder in `backups` to another disk. A backup on the disk that breaks is no backup.
2. Keep a copy of your installation settings there too, the file `.env`. It holds the access code of
   the printer and the password of the database, so keep it to yourself.
3. Keep a copy of this guide there as well. You also find it in the Filamentry repository, as
   `docs/guide.md`.

To make one every night at 3:00, open the list of planned commands with `crontab -e` and add this
line, with your own folder in it:

```
0 3 * * * cd /path/to/filamentry && ./scripts/backup
```

Backups are never deleted by themselves. Keep at least the last 7. This removes one:

```
rm -r backups/2026-01-15-0300
```

Set `FILAMENTRY_BACKUPS_PATH` to keep the backups in another folder, for example on a second disk.

<!-- section: restore -->
## Restore a backup

A restore replaces everything in Filamentry with a backup: models, filament, plans, history and
settings. The password of then comes back, and every device is signed out.

To keep the changes of today, make a backup first with `./scripts/backup`. Then run this, with the
name of the folder of your backup:

```
./scripts/restore 2026-01-15-0300
```

It checks the whole backup, tells how many changes you lose, and asks. Type `yes` to go on. After
that, sign in with the password you had then.

A backup can also hold other data, for example when it comes from another Filamentry. Then
everything in this one is replaced, and you sign in with the password of that data.

Your present data stays in use until the backup turned out to work, so there must be room for both. If
anything goes wrong, Filamentry goes on with the data it had. Nobody watches the printer meanwhile,
and near the end Filamentry is away for a moment. After a good restore the replaced data is kept in a
second database, until the next good backup. Your original files are never deleted: files that you
added after the backup stay on the disk, but not in the library.

Was it stopped halfway, for example by a power cut? Run the same command again. It finds out how far it
came, and asks whether to finish or to go back. If Filamentry was already running with the backup, it
also tells how many changes you made since. When you go back, those are kept in a second database too,
until the next good backup. Until you did this, no backup can be made, and the page "Storage and
backup" says so.

A backup of a newer version of Filamentry can't be put back in an older one. Update first.

<!-- section: new-server -->
## A new or broken server

For this you need a backup on another disk and your copy of the installation settings.

1. Install Filamentry on the new server, the same version or a newer one.
2. Put your copy of the installation settings in place, as `.env` in the Filamentry folder. Without a
   copy, fill them in again as at a first installation: nothing in your library depends on them.
3. Start Filamentry with the commands at the top of this guide.
4. Copy the folder of your backup into `backups`.
5. Run the command below, with the name of that folder.
6. Open Filamentry and sign in with the password you had then. You don't have to set it up first.
7. Stop using the old server once this one works. Two servers that go on with the same data can't be
   told apart.

```
./scripts/restore 2026-01-15-0300
```

<!-- section: rights -->
## Folders and rights

Filamentry keeps its data in Docker volumes, which need nothing from you. When you point it at your
own folders instead, make them before you start. Filamentry runs as user and group 10001.

- `FILAMENTRY_ORIGINALS_PATH`, `FILAMENTRY_DERIVED_PATH`, `FILAMENTRY_CACHE_PATH` and
  `FILAMENTRY_PICTURES_PATH`: Filamentry reads and writes them, so give them to 10001:

```
sudo chown -R 10001:10001 /path/to/filamentry-data
```

- `FILAMENTRY_WATCHED_PATH`: the folder with your model files. Filamentry only reads it, and never
  changes anything in it, so it stays yours. User 10001 must be able to read it:

```
chmod -R o+rX /path/to/models
```

Open `/folders` and choose Watch a folder. You can watch a subfolder or the entire model folder.
The entire folder includes files directly inside it. Filamentry waits for a file to stop changing
before adding it.

The folder for backups is yours: whoever runs `./scripts/backup` must be able to write in it.

A disk or share that is connected inside a watched folder is looked after on its own. When it can't
be reached, is empty, is on another disk or is gone, Filamentry asks about that subfolder and checks
the rest as usual. Two limits: a share mounted from the same disk as the watched folder has no device
number of its own, so Filamentry can't notice that it is away, and its files count as missing after
two checks (the library keeps its own copies). And on XFS, FAT, exFAT and some network shares, a disk
that is swapped for another one with the same numbers isn't noticed.

<!-- section: printer -->
## Printer

Filamentry only watches a printer. It never starts, pauses, stops, moves or heats it, and sends it no
files and no settings.

The demo printer plays a recording. It only runs when you add `--profile demo` to the start command,
before `up`. Its address is `FILAMENTRY_REPLAY_URL`. It goes away when you
remove the demo data in the settings, and comes back when you load that again. With your own printer
turned on as below, that one is watched, and the demo data doesn't change it.

The connection to the ELEGOO Centauri Carbon 2 is not yet tested on a real printer, and is off unless
you turn it on:

1. Set `FILAMENTRY_CC2_ENABLED=true`.
2. Set `FILAMENTRY_CC2_HOST` to the address of the printer in your home network.
3. Set `FILAMENTRY_CC2_ACCESS_CODE` to the access code that the printer shows. Keep it to yourself.
4. Start Filamentry again.

<!-- section: ai -->
## Set up AI

Ask whoever looks after your Filamentry server to connect it to an OpenAI-compatible AI server on
your own network. If you have loaded the example data, you can try the sample AI from AI settings.

1. In Filamentry's installation settings, set `FILAMENTRY_AI_PROVIDER=openai_compatible`.
2. Set `FILAMENTRY_AI_BASE_URL` to the AI server's API address, including its API path (often
   `/v1`). If the server requires a key, set `FILAMENTRY_AI_API_KEY` and keep it private.
3. Set the models you want to use. `FILAMENTRY_AI_TEXT_MODEL` enables text features,
   `FILAMENTRY_AI_VISION_MODEL` is for camera pictures, and `FILAMENTRY_AI_EMBEDDING_MODEL` is for
   search by meaning.
4. Start Filamentry again. In AI settings, turn on **Use AI** and choose **Test connection**.

<!-- section: timezone -->
## Time zone

Set `FILAMENTRY_TIMEZONE` to your time zone, such as `Europe/Brussels`. The server uses it for days
and dates. In this version the screens always show times in Europe/Brussels.
