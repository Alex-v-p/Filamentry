# Filamentry

A private, self-hosted 3D model library that also knows your filament, your print schedule and what your printer is doing. The printer connection is read-only.

- What it should do: [docs/handover](docs/handover/START-HERE.md)
- How it is put together: [docs/architecture](docs/architecture/README.md)
- Working on it: [CLAUDE.md](CLAUDE.md) and [docs/development](docs/development/containers.md)

## Try it

You need Docker. The demo uses synthetic data only: no printer, NAS or AI node.

```bash
./scripts/up-dev
```

Then open http://localhost:4600.
