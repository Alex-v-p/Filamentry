<div align="center">

# Filamentry

**Your 3D models, your filament and your print queue, in one place at home.**

Filamentry is a private, self-hosted library for people who 3D print. It knows what you want to print, whether you have the filament for it, and when you need to be back at the printer.

[What it does](#what-it-does) · [Try it](#try-it-in-five-minutes) · [Install](docs/install.md) · [Guide](docs/guide.md) · [How it is built](#how-it-is-built) · [Status](#status)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/library-dark.webp">
  <img src="docs/images/readme/library.webp" width="860" alt="The library with a four-bay NAS enclosure, a planetary fidget, a lamp shade, a vase, a desk organiser and a headphone stand. Each tile shows its size, filament and when it is planned.">
</picture>

</div>

## Why

A 3D printing hobby ends up in too many places: model files in a downloads folder, a rough idea of what is left on each spool, and a project of nine plates that you keep in your head. Filamentry brings those together and answers three questions:

- **What do I have?** Models, parts, revisions and how they came out.
- **Can I print it?** Grams on each spool, minus what is already promised to other prints.
- **What is next, and when?** A plan that fits the hours you are home.

It runs on your own server, for one owner. It needs no cloud account, and it only ever *watches* a printer.

## What it does

### A library that understands models with several parts

<img src="docs/images/readme/model.webp" width="860" alt="The page of the NAS enclosure: a 3D view, and a list of six parts with how many pieces are still needed.">

- Turn a model around in the browser, measure it, and see its size and filament at a glance.
- Keep an enclosure with six parts together as **one** model, with the number of pieces that each part needs.
- Add STL, 3MF and sliced G-code files, by hand or from a folder that Filamentry watches. Your original files are never changed.
- Keep revisions, and note which one fits. Search in English or Dutch, and see why something matched.

### Filament that adds up

<img src="docs/images/readme/filament.webp" width="860" alt="The filament page: four printer slots with a coloured spool each, and a table with grams on the spool, reserved and free to use.">

- See per spool what is **on it**, what is **reserved** for planned prints and what is **free to use**.
- Weigh a spool to put the number right. A print counts once, and every change can be undone.
- An estimate looks like an estimate (≈), and unknown stays unknown instead of turning into zero.
- Print labels with a short code for spools that look the same.

### A plan around your day

<img src="docs/images/readme/planner.webp" width="860" alt="The planner says Be back at 17:30, with a timeline of five days in filament colours and a list of moments to change plates.">

- Enter when you can change plates. Filamentry looks for an order that finishes early with few trips to the printer.
- **"Be back at 17:30"**: the plan says when it needs you, what to take off and what to start.
- Long prints go through the night if you allow it. Filament for the whole plan is reserved as soon as you accept it.
- When something goes differently, tap **Failed** and the retry is queued.

### Quick at the printer

<p>
  <img src="docs/images/readme/phone-log.webp" width="270" alt="Logging a print on a phone, with the spool and the grams already filled in.">
  <img src="docs/images/readme/phone-filament.webp" width="270" alt="The printer slots on a phone.">
</p>

Logging has to be quicker than not logging, so the likely spool and grams are filled in already.

| At the printer | Taps |
| --- | --- |
| Log a print, also without a model or a spool | 2 |
| Started, Done or Failed on the next plate | 1 |
| Undo a print you logged | 2 |
| Add a spool now, details later | 2 |

### Keeps an eye on the printer

<img src="docs/images/readme/printer.webp" width="860" alt="The printer page with the simulated printer: a drawn camera picture, the expected end time, temperatures and slots.">

- Progress, temperatures, slots and camera pictures on one page. The picture above shows the built-in simulated printer.
- **Read-only by design.** Filamentry has no way to start, pause, stop or heat anything, or to send a file.
- Alerts in one inbox, and optional camera detection that you first try on your own pictures.

### AI, if you want it

Off by default. Connect a server of your own that speaks the OpenAI-compatible API, and Filamentry can suggest tags and descriptions, answer questions about your collection and search by meaning. You decide about each suggestion. It never falls back to a cloud service by itself.

## An example: a NAS enclosure

1. **Add the files.** Six STL files become one model with six parts. The drive caddy is needed four times.
2. **Plan it.** *Plan this project* puts nine plates in the queue: about 820 g of PETG in two colours.
3. **Accept the plan.** The filament is reserved. The first drive caddy starts when you come home, and the long ones run overnight.
4. **Print.** Tap **Done** when you take a plate off. The spool goes down by the grams used, and the model page counts one piece more.
5. **One fails?** Tap **Failed**. It goes back in the queue, and the pieces that are done stay done.

## Try it in five minutes

You need Linux with Docker Engine 25 or newer, the Compose plugin and `git`. The first start downloads and builds everything, which can take a while longer.

```bash
git clone https://github.com/Alex-v-p/Filamentry.git
cd Filamentry
./scripts/up-dev
```

Open http://localhost:4600, enter the setup code that the command shows, and choose a password. Then load the sample models, spools and simulated printer in **Settings**.

This is the development version with a known database password, so use it only to look around. For daily use, with your own password, https, a models folder and backups, follow **[Install and first use](docs/install.md)**.

## How it is built

```mermaid
flowchart LR
  B[Browser] --> W[Web app<br>Angular, Tailwind, Three.js]
  W --> A[API<br>FastAPI]
  A --> D[(PostgreSQL)]
  K[Worker] --> D
  A --> F[(Your files)]
  K --> F
  K -. watches, read-only .-> P[Printer]
  K -. optional .-> I[Your own AI server]
```

One modular API with a worker beside it, one database, and Docker Compose around it. Amounts are exact decimals, times are stored in UTC, and a repeated request never books something twice. The web client is generated from the API's contract, and every push runs all tests against a real PostgreSQL.

| Folder | What is in it |
| --- | --- |
| [`apps/web`](apps/web) | The web app |
| [`services/api`](services/api) | The API, the worker and the database migrations |
| [`docs/architecture`](docs/architecture/README.md) | How it is put together, and why |
| [`docs/design`](docs/design/README.md) | The design, screen by screen |
| [`docs/handover`](docs/handover/START-HERE.md) | What Filamentry should do |
| [`docs/development`](docs/development/containers.md) | Working on it |

## Status

Filamentry is young and made for one household first. It can be used every day, with these limits:

- **Printer:** the link to the ELEGOO Centauri Carbon 2 is built, but it is off by default and **has not been tried on a real printer yet**. Everything else works without one.
- **Slicer files and AI:** tested with made-up files and a sample AI, not yet with real OrcaSlicer exports or a real AI server.
- **Looks:** the everyday screens became much quicker lately and still need polish. [The quick way](docs/design/QUICK-WAY.md) lists what will be redone.
- **Safety:** make [backups](docs/guide.md#backup), and never open Filamentry to the internet.

What changed is in the [changelog](CHANGELOG.md). No licence has been chosen yet.

<sub>The models in the pictures were made for this page. The spools, grams and prints are examples.</sub>
