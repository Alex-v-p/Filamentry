# Offline examples for plate planning and model ingestion

The CSV files model one large job. The three tiny 3MF archives test how an importer deals with missing or partial estimates. They are separate examples. All three archives contain invented tetrahedra and no machine commands. Never dispatch them to a printer.

Run `python3 make_samples.py` from this folder to verify both CSV files and rebuild the archives under `generated/`. Python 3.9+ with only the standard library is enough. An optional output directory can be passed as the first argument. The script does not use a network, slicer or printer.

## A 12-plate enclosure

The plate estimates in `plates.csv` are transcribed from an OrcaSlicer 2.5.4 re-slice report for a 0.4 mm PETG project on a Centauri Carbon 2. They describe the saved black and white configuration. The user’s actual model, slicer settings, machine addresses and paths are excluded. The 2.4.2 save version in the original 3MF was different from the version used to generate these estimates. Record the *estimate source* separately from the project’s authoring tool.

- Treat `plate` as a project-local identifier and keep leading zeros. Each duration in seconds includes only the estimate supplied by the slicer. It excludes time waiting for an operator, handling, a failed print or a repeat.
- `reserve_g` is the total safe-to-plan allocation for each plate in this example. Compute it as `ceil(estimate_g × 1.08 + 3)` with decimal arithmetic. Apply the ceiling to individual plates. Keep the margin editable. Do not deduct the buffer as consumed filament or add it twice.
- `spools.csv` uses invented gross, tare and remaining weights. They are a test inventory, not measurements. Keep one weight history per physical spool. Check `net = gross − tare` and flag impossible or old measurements.
- The demo below assumes that a plate uses one spool without a mid-print switch and keeps the saved colour. Treat this as a test configuration. The wider product can support multiple materials per plate, approved substitutions and per-printer switching capabilities.

| Scope | Estimated use | Sum of reservations | Slicer time |
|---|---:|---:|---:|
| Plates 01–11, including fit tests | 1,081.47 g | 1,209 g | 275,877 s (76 h 37 min 57 s) |
| All 12, including the optional nut holder | 1,110.57 g | 1,244 g | 290,404 s (80 h 40 min 04 s) |

**One feasible assignment** uses Black A for 01 and 05 (174 g), B for 06 (150 g), C for 10 (162 g) and D for 11 (158 g). White covers 02, 03, 04, 07, 08 and 09 (565 g). It leaves 19 g unreserved on White. This is a feasibility check, not an optimality claim. Equally good assignments are acceptable.

### Cases worth automating

1. Adding plate 12 takes White to 600 g reserved, 16 g over its 584 g available. There is enough filament overall. If the optional tool must stay white, state the shortfall. If a colour change is proposed, require approval and fresh estimates for the changed plate.
2. Replace White with two white spools containing 292 g each. There are still 584 g available for plates 01–11. The 314 g frame reservation now exceeds either spool. Report that specific conflict under the no-switch policy.
3. For an example fit gate, require explicit approval of 01 and 02 before 03–11, and approval of the first rail pair before repeating it on 07–09. These are sample dependencies, not embedded slicer settings. Show the tentative schedule beyond each gate and react to a failed test.
4. Suppose plate 06 fails after consuming a measured 44 g. Black B then has 114 g, not 8 g. Release the failed job’s reservation and reserve for any retry separately. If 01 and 05 already finished, preserve them. Rerunning the same failure event must not deduct a second 44 g.
5. Plate 04 takes 20 h 40 min 09 s. Starting at 06:20 under a fixed UTC offset gives a 03:00:09 finish next day. Represent “no overnight running”, “no overnight swaps” and “prefer daytime finishes” as different policies.

## Model library and import fixtures

The archives in `generated/` are reduced examples for parser development. They mimic selected Orca-style metadata fields. They are neither full exports nor proof of slicer or printer compatibility. Estimates are fictional, intentionally unrelated to the tiny meshes. All `.gcode` members contain only comments. Importing any fixture should result in **no printable payload**.

| Archive | First plate | Second plate | Expected handling |
|---|---|---|---|
| `unsliced.3mf` | Unknown grams and time | Unknown grams and time | Save model and plate names. Offer manual estimates or slicing. |
| `partial.3mf` | 12.50 g black, 1,800 s | Unknown grams and time | Preserve known estimates and mark the project incomplete. |
| `estimated.3mf` | 12.50 g black, 1,800 s | 15 g black + 5 g white, 3,600 s | 32.50 g total and 5,400 s. Split requirements by material slot. |

### What the original files showed

Observed locally in three project files. These conventions can vary by slicer and version.

- The enclosure file had `Metadata/project_settings.config` in JSON. The actual entries under `filament_type` were PETG despite a default PLA profile. The settings for the job matter. Do not infer the material from the printer default.
- In `Metadata/model_settings.config`, each XML `plate` held metadata with `plater_id`, `plater_name` and an empty `gcode_file`. Object instances mapped to separate object records. A `Metadata/slice_info.config` file existed but contained only a header. Neither thumbnails nor this file’s presence establish that anything was sliced.
- Two separately inspected sliced CC2 projects included XML `plate` elements in `Metadata/slice_info.config`. Match their `index` to the corresponding `plater_id` rather than reading ZIP members in order. In these files `prediction` was seconds and `weight` was total grams. The `filament` attributes included `id`, `type`, `color`, `used_m` and `used_g`. A plate total and its per-filament breakdown describe the same material. Never add them together.
- A sample duration of 3,925 seconds matched a G-code comment of 1 h 5 min 25 s. A total of 11.55 g matched both the filament entry and the total-filament comment. Read comments as data. Track source and conflicts if values disagree. Never execute embedded commands during import or use a profile name to infer that a job is printable.
- Separate library eligibility, metadata completeness, scheduling eligibility and the match to an externally observed print. For instance, a record can be visible and sortable while lacking an estimate. A user can plan from confirmed manual estimates without attaching a machine-ready toolpath.

Keep originals immutable. Put limits on input size, decompressed bytes, entry counts and XML complexity. Disallow traversal, external XML references and external resource resolution. Test these synthetic cases first, then verify an actual current export locally before declaring a live import path supported.

## Library preview examples

The two binary STL files in `models/` are synthetic geometric examples for the two sleeve revisions in [catalogue.json](catalogue.json). Both have two closed half-shells in one file. Assume millimetres for these fixtures. Version a has a 25 × 27 × 18 mm bounding box and b is shorter at 25 × 27 × 12 mm. Each has 776 triangles. The model record's 25 mm tag describes the nominal diameter of the assembled sleeve. The extra 2 mm in the displayed height of the flat footprint comes from the gap between the halves. Rotate them, compare dimensions and confirm that the shorter version is associated with the successful test note. These test shapes are not the owner’s production designs. The illustrative mass and fit history are independent of the test mesh.
