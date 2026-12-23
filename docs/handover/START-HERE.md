# Filamentry

Project name **Filamentry** · Suggested repository `filamentry`

One refined model library, filament tracker, scheduling tool and read-only printer monitor. The model library is the main reason to open the app.

This is a product handover for one independent repository. The owner's interview answers are incorporated. The owner supplies the session prompt and decides how the work proceeds. The handover sets the scope and supplies test material. It contains no production application or live connection.

## What's in this folder

- [Owner decisions](OWNER.md) are the reference for priorities and boundaries.
- [Product scope](PRODUCT.md) describes behaviour, real use cases and observable results. The examples are not a page or delivery plan.
- [Shared platform](PLATFORM.md) covers the common stack, AI controls, sign-in, Compose and action history.
- [Integration notes](ENGINEERING.md) distinguish real system concepts from simulated ones.
- [Offline guide](MOCK.md) describes runnable local data sources and tests.
- [Plate and inventory examples](fixtures/README.md) use a real slicing report and invented spool weights. Two synthetic STL revisions are available for preview. Three artificial 3MF import cases contain no printable toolpaths.
- [Catalogue examples](fixtures/catalogue.json) cover successful and failed revisions, a Dutch alias, duplicate data and missing sources. The mock simulates observations of externally started jobs.
- A local, read-only CC2 connection is valuable later for camera, firmware and telemetry validation. The owner keeps using OrcaSlicer. No printer control, NAS administration or node access belongs in a Claude session.

## Verify the supplied material

From this folder with Python 3.10+ and its standard library, the two commands below run offline. The server check briefly opens a loopback port and exits. Full mock use is described in MOCK.md.

```sh
python3 fixtures/make_samples.py
python3 mock/server.py --check
```

All connection details are placeholders or loopback endpoints. No credentials, real household event stream, personal video files, device serials or private network addresses are included. Keep this archive private. If the owner’s repo already has a CLAUDE.md, keep the handover in its own subfolder to preserve existing instructions.
