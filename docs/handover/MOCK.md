# Library and read-only printer replay

Use Python 3.10+ from the unzipped folder. There are no third-party packages, device credentials or vendor services. No connection to the printer, NAS, AI provider or model sites is required.

```sh
python3 fixtures/make_samples.py
python3 mock/server.py --check
python3 mock/server.py
```

The first command verifies the planning examples and rebuilds three tiny synthetic 3MF files. The second runs the HTTP tests on a temporary loopback port and exits. The third starts the mock at `http://127.0.0.1:8793` until Ctrl+C. To use a different local port add `--port 8893`. Consume the service from a backend on the same host. A browser on another device cannot use the developer machine’s loopback address directly.

**The entire mock is read-only.** Every response has an `X-Simulation: true` header. The sample observations describe jobs started outside this application. No endpoint operates a printer, writes to its files, changes a simulation, runs a slicer or executes toolpaths. App edits belong in the application's own database. These responses describe a normalized test adapter. They establish no facts about real ELEGOO firmware, supported sensors, LAN routes, video formats or CANVAS data availability.

## Start with the library

1. Seed a local app store once from GET `/v1/models`. Search for “muurdoorvoer” and then “the two halves that go through the wall for a network cable”. Surface the 25 mm split sleeve, the poor fit of revision a and the confirmed fit of revision b. Show which fields support a result. The seed contains aliases and AI tag proposals. It provides no live embedding service. Establish a lexical baseline, then test genuine semantic retrieval separately. Accept or reject suggestions locally and verify that reseeding does not erase the decision.
2. Keep the missing link as a reference. Never fetch the example.invalid domain. The two sample catalogue entries share the same archive. Detect the duplicate without losing their collection memberships. Test versioned file imports using the [three parser examples](fixtures/README.md).
3. GET `/v1/spools` and `/v1/plates` yield CSV values as strings. Convert weights to decimal grams and durations to seconds. Parse “false” explicitly. Keep leading zeros on plate IDs. The 12-plate enclosure, tiny 3MF parser cases and observed printer jobs are distinct datasets. The owner continues to slice in desktop OrcaSlicer.

## Replay the printer recording

GET `/v1/printers` gives the two capability profiles. GET `/v1/basic` has limited telemetry, null temperature values, no channel data and no camera. Test unsupported features independently of temporary outages. GET `/v1/bench/replay` returns the complete synthetic series for a test runner. For a chronological demo, request successive steps using the URLs below. The default step is 0. No wall-clock time passes between requests unless the client advances its own playback cursor. Do not expose a future result in the current view.

```sh
base=http://127.0.0.1:8793
curl -s "$base/v1/models"
curl -s "$base/v1/printers"
curl -s "$base/v1/bench?step=4"
curl -s "$base/v1/bench?step=5"
curl -s "$base/v1/bench/camera.svg?step=6" -o demo-frame.svg
curl -s "$base/v1/bench/alerts?step=7"
curl -s "$base/v1/bench/history?step=12"
```

| Step | Observation | Product check |
|---|---|---|
| 0 | Idle with an empty bed image | History and alerts are empty. |
| 1–3 | Externally started attempt A switches between two channels. Glare looks like a lifted corner once. | Channel labels come from a synthetic manual mapping. The third is empty and fourth unknown. Let the user dismiss a false positive without marking the job failed. |
| 4 | Camera unavailable. Nozzle drops 30 °C and estimated finish moves 15 minutes later. | Camera GET returns 503. Fresh status and both example alerts remain visible. The example is not a hardware alarm threshold. |
| 5 | Telemetry interrupted while camera returns | Show unknown state with last observation and age. Keep the fresh frame. No invented ETA, progress or material usage. |
| 6–7 | Two frames show possible loose strands | One reviewable incident has two findings. The device still reports printing. Do not send a second notification merely because the same observation was polled again. |
| 8 | Both streams unavailable | Keep history, label the gap and avoid inferring that the machine stopped. |
| 9 | Telemetry returns with an explicit failure | Record one failed attempt. Link a library revision only with evidence or manual confirmation. Ask about actual usage per affected physical spool. |
| 10–12 | A different job B appears and finishes | Preserve A’s history, recognize the separate external attempt and keep actual weights unknown until entered. |

### Semantics of the four step endpoints

- `/v1/bench?step=N` returns the observation at a UTC instant. A telemetry gap yields HTTP 200 with stale=true, unknown current status, null live readings and a separate last_known summary. A channel number never proves the identity or net weight of a physical spool.
- `/v1/bench/camera.svg?step=N` gives a synthetic illustration or 503. A generic device without the capability has no camera route and returns 404. SVGs are meant for presentation testing. They are unsuitable for training or evaluating a vision model.
- `/v1/bench/alerts?step=N` returns observations through N. Treat the stable event id as the deduplication key and incident_id as the grouping key. Camera scores are scripted examples. They cannot establish accuracy. Use the same review workflow for a later detector. Camera alerts never change the print outcome, spool ledger or hardware. Notifications in development can go to a local test inbox.
- `/v1/bench/history?step=N` returns one record per observed attempt through N. Last observed state may be older than the current step. This sample history is derived from the observations and does not imply an available device history API.

## Checks for the implementation

- Invalid steps such as -1, 13 or a repeated step parameter return 400. A valid JSON object POST is rejected with 405 and Allow GET. The common server can reject malformed request bodies with 400 before dispatch. Unsupported HTTP methods have no handlers. There is no printer control API.
- Reload steps 6–12 twice and restart the app. Expect one camera incident for the two loose-strand observations, one explicit failure and one completion. Check that the library and any manual inventory entries persist. Rewinding the test cursor must never duplicate a real-world action.
- Independently try the [44 g partial loss](fixtures/README.md) on the single-colour enclosure example. Enter the loss once and repeat delivery of the same ledger event. Black B should have 114 g remaining. Camera scores, percentages and channel switches supply no measured grams.
- Without listening ports, import the adapter directly. From this folder, run `python3 -c 'from mock import adapter as a; print(a.route("GET", "/v1/bench", {"step":["5"]}, {}, {}))'`. The tuple contains status code, data and headers. No external systems are used.
