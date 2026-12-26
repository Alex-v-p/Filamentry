# Printer adapters, file handling and planning

## Where to start

The owner uses Fedora and the desktop version of OrcaSlicer to slice and send jobs to an ELEGOO Centauri Carbon 2 in LAN mode with CANVAS multicolour. TrueNAS and the existing homelab are candidate locations for storage and the app. Operating the hosts is outside this app. The owner's 0.4 mm PETG project was saved in OrcaSlicer 2.4.2 and measured separately using 2.5.4. Preserve version and profile information with the estimates. Installed firmware and camera transport remain unverified.

The [fixture guide](fixtures/README.md) explains the 12-plate job and two-spool trap. [The test server](MOCK.md) supplies a synthetic, read-only replay of externally initiated attempts. It tests interactions and error handling without a printer.

## Keep the records distinct

| Record | Why it needs an identity |
|---|---|
| Model and revision | A saved design can have several sources, licence notes, files, sizes and generations. A reprint must identify what previously fit. |
| Source file and preview | Hash original bytes for deduplication, separate references from physical blobs and regenerate derivatives independently. A missing file keeps its metadata. |
| Slicer project and plate | A plate can reference many models and orientations. A model may appear across multiple plates. Preserve the slicer's plate ID separately from a display order. |
| Slice | Immutable association with an exact plate revision, printer family, nozzle, bed, settings, material channels, estimate provenance, payload digest and compatibility status. |
| Physical spool | Unique spool ID independent of product, colour, slot or rack. Keep tagged lot, tare and weight observations with source and date. |
| Slot assignment | Which spool was actually loaded on which printer during an interval. An external slot and an unknown slot are distinct. |
| Reservation | Intended consumption plus a planning allowance for a particular attempt. Released, committed and expired are distinct. |
| Print attempt | One try with an immutable plan snapshot, target printer, toolpath identity, optional observed job ID, status transitions, evidence and result. A retry gets a new ID. |
| Inventory entry | A measured usage, estimate, correction, receipt or disposal with unit and origin. Prevent duplicate processing of the same attempt and event. |
| Schedule revision | Constraints, allocations, overrides, pinned work, decision reasons, score and unresolved conflicts. A what-if plan cannot spend inventory. |

Example material ledger. Black B weighs 359 g gross, tare 201 g, net 158 g. Reserving 150 g for plate 06 leaves 8 g available for other jobs. Physical stock remains 158 g. On failure, a measured 44 g was spent. Releasing the reservation and settling that attempt leaves 114 g net. An identical second report changes nothing. A later scale reading should reconcile to a new balance with a recorded delta. Do not silently charge the estimate, the measured use and the reservation together.

## Import pipeline

1. Accept an uploaded file or explicitly mapped library root. Watch for partial copies. Scan incrementally and preserve ownership of source files. A disconnected mount is an outage. Never prune originals on a failed scan.
2. Identify by contents and format. Keep the original and a derived preview independently. Bound archive expansion, path depth, byte counts, XML processing, mesh complexity and thumbnail decoding. Disable external XML resources. Never execute instructions in names, embedded scripts, configuration, comments or model descriptions. Keep parsing isolated from hardware control.
3. For an Orca-style 3MF, inspect model geometry, object instances, plates, settings, slice metadata and any referenced payload separately. Match plate IDs explicitly. An unsliced project is still a valid model library item. Missing estimates are unknown. Partial estimates stay per plate. Comment-only test files cannot be printed.
4. Normalize per-channel material, colour, grams, time and model usage versus purge/support where supplied. Preserve unknown breakdowns. Compare totals against components with a rounding tolerance. Flag conflicts for review rather than summing overlapping figures. Track whether priming and purge are included.
5. Keep estimates from manual entry, slicer output, historical values and predictions distinguishable. Make stale estimates visible after material, orientation, nozzle, settings or revision changes. A printable mesh still requires slicing and sending through the owner’s desktop workflow.
6. Importing external metadata, where enabled, preserves the source link, author, attribution, licence, fetch date and version. Respect the source's supported access methods. A saved link can exist without a downloaded file. Don't mirror restricted content. A failed website request must never block local search.

## Scheduling semantics

Use integer seconds and fixed-precision weight units. Keep `remaining`, `reserved` and `available` separate. For the sample dataset the per-plate reservation is `ceil(estimated grams × 1.08 + 3)`. This is a scenario setting. Make buffers configurable and specify whether per-plate or per-channel overhead is being applied. Different colour channels with the same material can still require different physical spools.

**Hard constraints** include the actual capabilities, validated slice, nozzle/profile compatibility, available channel count, separate per-spool capacity at every step, accepted substitutions, mutually exclusive machine time, dependency and fit-test gates, fixed completed or active work and any explicitly forbidden time windows. Split across spools only when the configuration, process and operator support it. Never assume that similar colours, nominal filament type or an available feeder guarantee successful continuation.

**Preferences** can include end time, operator interventions, leftover spools, purge, changes, queue fairness, deadlines and idle time. Apply the owner’s ranking from PRODUCT.md. Show what won and why. A print can finish at night and remain on the bed until someone is available. That differs from an overnight printing ban. Reserve handling time for unloading, cleaning, loading and any changeover. For clocks crossing daylight saving time, calculate elapsed seconds on real instants and interpret availability in the configured local timezone.

**Approach.** Build a small deterministic feasibility checker first. A simple enumeration on tiny examples is the correctness oracle. For larger sets compare a constructive heuristic and a bounded solver, or select an equivalent approach. Bound wall time and report whether the result is proven optimal, feasible, timed out or infeasible. A timeout without a solution is not a proof of impossibility. Explain specific shortages and offer relaxations as proposals with deltas. Constraints the user locked never disappear during a replan.

**Replanning.** Save a revision before accepting changes. Freeze completed and running work. Invalidate affected reservations atomically on failure. Use actual consumption if known, otherwise show uncertainty and request a reading. Respect manually pinned plate order and pending fit checks. Present differences and reasons. The schedule is advisory. It never sends machine commands.

## Observer plugin contract

Each provider advertises supported read capabilities and the freshness of each signal. Separate unsupported, unknown, permission denied, unavailable, stale and fresh. A connection includes configuration and validation, observing device status, subscribing to changes, optional frame retrieval, available temperatures, ETA, channel reports, external job transitions and alert inputs. The interface contains no method to change printer state. Unknown formats must surface an integration diagnostic.

- Review [ELEGOO Link's official SDK and support list](https://github.com/elegooofficial/elegoo-link) and its [CC2 adapter](https://github.com/elegooofficial/elegoo-link/blob/main/src/lan/adapters/elegoo_cc2_adapters.h) for supported local status and message handling. The SDK includes a CC2-specific MQTT implementation. Wrap only observation functions, even if a vendor library offers more. Verify the actual firmware, SDK revision, compatibility and camera support. Avoid equating a CC2 with the earlier CC1 or a generic Klipper implementation.
- The owner already uses LAN mode. Keep that setting and the existing Orca workflow unchanged. [ELEGOO's Combo FAQ](https://wiki.elegoo.com/en/faq/centauri-carbon-2-combo) gives vendor context. Confirm exact hardware locally. The method for viewing frames can differ from the telemetry path. Never assert a particular camera URL, access mode, number of simultaneous clients or available channel data without verification.
- The phone and desktop should share backend observations. The owner can open the same view on both without multiplying sessions to the printer unnecessarily. Report time of capture or receipt and actual update cadence. Limit reconnect rates. The authenticated app should not leak a camera endpoint, access code or device serial into a client URL or diagnostic export.
- A generic telemetry-only provider demonstrates portability. [Moonraker's printer API](https://moonraker.readthedocs.io/en/latest/external_api/printer/) is a possible future family, not a simultaneous hardware requirement. Validate imported examples against the owner's [OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer) build. There is no requirement to run a slicer on the server.

## Validate independently

1. **Connection.** In a later supervised local check record variant, firmware, SDK revision and authentication requirements. Compare the app's reported status with the device and existing slicer. Keep secrets in local configuration. Claude's coding session need not reach the LAN.
2. **Camera.** Test an actual fresh frame, stream recovery, stable playback on a phone, a stalled feed, independent telemetry loss and an ordinary printer reconnect. Determine whether authentication, availability, transport or decoding explains an issue before suggesting a cause. Retain a diagnostic that is safe to share.
3. **Observation.** Compare an ordinary job submitted through Orca with the resulting printer timeline. Preserve external file IDs if reliable, choose a local attempt ID, deduplicate observations and track uncertainty when joining a running job. An unobserved period is a gap. A disconnect alone proves neither failure nor completion.
4. **CANVAS.** Associate a channel with its physical spool and the time the mapping was valid. A channel number, reported colour or filament ID need not identify the spool. Deal with two same-colour spools, unobserved manual changes, purge material and multiple channels using the same product. If usage per slot is absent, mark it unknown. Never infer grams from camera images or percentage progress.
5. **Vision.** Establish an owner-approved local sample of good prints, failures, glare, occlusion and poor lighting. Measure false incidents per print hour, missed labelled failures in the evaluation sample, detection delay, duplicate suppression and coverage. Scripted events and mock SVG frames only test the alert plumbing. Use confidence and evidence, not an unexplained verdict.
6. **Recovery.** With an unavailable device the local model library, manual ledger and plan remain usable. Disabling the connector stops all local observations and can remove its credential. No action changes the printer or Orca configuration.
