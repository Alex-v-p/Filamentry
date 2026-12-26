# Filamentry · owner decisions

One refined model library, filament tracker, scheduling tool and read-only printer monitor. The model library is the main reason to open the app.

## Importance and boundaries

The model library is the primary experience. Inventory, planning and CC2 monitoring are important parts of the same product. The owner wants them developed together and linked from the outset. Do not treat the latter as separate future apps or use the order in these documents as a delivery sequence.

## Confirmed answers

- The ELEGOO Centauri Carbon 2 is in LAN mode. The owner uses CANVAS and multicolour printing. The camera is important. A different CC2 viewing project used to work and recently stopped. Its name, failure cause and firmware are unknown. Do not assume a cause.
- **Observe only.** Status, camera, temperatures, ETA, alerts and history. No start, pause, resume, stop, upload to the printer, movement, heating, feeder control, file deletion or device configuration. Neither owner nor AI needs these actions in this application.
- Desktop OrcaSlicer does the slicing and sends jobs. Import projects and already-sliced files with estimates. Uploading a file to this private model library is distinct from sending it to the printer.
- Local folders, uploads, previews, versions, tags and source links are desired. No online marketplace, scraper or public sharing platform is required. Support the CC2 first and let other printer families fit behind a plugin interface.
- AI priorities are tagging, model summaries, natural-language library search and possible print-failure detection from the camera with alerts. Use detection to invite a visual check. Do not intervene in a print.
- Weigh physical spools, subtract tare, deduct estimated use and reconcile manually. Support several CANVAS colours and per-slot estimates without requiring RFID, automated refill, external inventory software or QR labels.
- Respect material sufficiency and the owner's sleep and work constraints before seeking an early finish. Minimize waste and interventions within that. Hours are editable. A plan describes when the operator should act. It is never a dispatch queue.
- A password is welcome but not essential for this app. Support the shared single-password option. The printer's own LAN authentication is independent of the app's sign-in. Never bypass it.
- A polished combined solution is the success criterion. No commercial storefront, multi-user service or public release was requested.

## Facts to discover locally

Firmware, actual camera transport, available CANVAS telemetry, the source of the old camera failure, exact time windows, spool tare measurements and file roots are not known. Simulate them honestly and expose their status in the product. Multicolour support does not establish automatic refill.

## Shared preferences

Each project gets its own repository and the owner's own Claude prompt. Angular, Tailwind CSS, Python and PostgreSQL are the common stack. Use Docker Compose, English, PC and phone support over LAN/VPN, simple password-hash authentication, AI controls and action history. Additional services are allowed when useful. [Shared requirements](PLATFORM.md) distinguish the requested behaviour from suggested implementation details. Page structure, visual design and the development approach are intentionally left open.
