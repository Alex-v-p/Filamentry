# Architecture

One Angular app, one modular Python API, one worker from the same image, and PostgreSQL. A personal, single-owner app doesn't need separately deployed services; module boundaries keep the parts independent.

```
apps/web/                      Angular + Tailwind CSS
  src/app/core/                API client (generated), auth, shell
  src/app/shared/              design tokens and shared UI components
  src/app/features/<feature>/  one folder per destination
services/api/
  src/filamentry/core/         shared building blocks
  src/filamentry/<module>/     feature modules
  migrations/                  Alembic, one head
  openapi/api-v1.json          committed contract, source of the web client
tools/mock-printer/            containerised handover replay (test tool, loopback/internal only)
infra/                         reverse proxy and database helpers
```

## Modules

| Module | Owns |
| --- | --- |
| `core` | Settings, database session, errors, clock, IDs, job queue |
| `auth` | Single-password sign-in, sessions, rate limiting, CSRF |
| `activity` | Append-only action history with correlation and actor |
| `library` | Models, revisions, sources, tags, collections, stored files, search |
| `imports` | Bounded STL/3MF parsing, plates, slices, previews, watched folders |
| `spools` | Physical spools, weigh-ins, slot assignments, reservations, the ledger |
| `planner` | Projects, the draft, calculated and accepted plans, which printed piece counts where |
| `printer` | Observer plugin interface, providers, observations, attempts, camera |
| `alerts` | Incidents and the local event inbox |
| `ai` | Provider adapter, controls, runs, proposals, detection |
| `catalogue` | Nothing of its own: joins what the others know for the library's screens |
| `filament` | Nothing of its own: joins spools, printer and prints for the Filament screens |

## Rules

- A module exposes service functions; routes are thin. Other modules use those functions, never its tables.
- A module that others depend on may not call them. When they have to know about a change, it announces it with `core/listeners.py`, in the same transaction, and `modules.py` says who listens. `library/in_use.py` announces which revision of a part is in use, and `imports` listens. The planner listens to that, to `printer` (`PrintChanged`) and to `spools` (`StockChanged`): see "Plans". When such a module needs an answer from the planner, it asks `core/plan_port.py`, which `modules.py` connects.
- `imports` never imports `printer`, `spools` or `planner`. The observer interface has no method that changes printer state.
- Slow or failure-prone work (previews, scans, AI runs, observation) runs in the worker from a PostgreSQL-backed job queue. Jobs are safe to deliver twice.
- Every meaningful change writes its activity event in the same transaction. Consequential requests carry an idempotency key.
- Original files are stored by content hash and never modified. A module that uses stored bytes outside the library (a print photo) holds them with `library.service.hold_file`; whatever removes unused originals leaves those alone. Derived files live in a separate volume and can be rebuilt.
- AI uses an OpenAI-compatible endpoint chosen in configuration, or the fake provider. There is no fallback between them.
- Alerts are grouped by a key that names the problem, with at most one open incident per key. A print's end or possible failure stays one incident per print; an outage, temperature or "needs you" alert that returns within `FILAMENTRY_ALERTS_REOPEN_S` (10 minutes) reopens the same one.
- An alert closes when the problem is seen to end (outages and temperature only after a period of good data), when the owner answers "Looks fine", or when monitoring is paused. What the owner closed stays closed, except a planned visit that gets a new forecast. Saying how a print ended (confirming, or accepting its estimate) handles its alerts in the same transaction. A note alone or "Don't know yet" says nothing about the result, and neither does a merge or a result that isn't counted yet, so "say how it went" stays open then.
- An own printer that left the settings (or isn't the chosen source any more) closes its open outage, temperature, "needs you" and moved-finish alerts as no longer watched. Alerts of the recorded demo don't get that reason.
- Pausing the monitoring closes an open outage, pause or temperature alert without claiming that it ended; a moved finish stays. When the same problem is seen after that, it counts as new.
- What a reading is compared with (`printer/reading_alerts.py`): the nozzle with the highest reading of the 60 seconds before it ("A sudden temperature change" in `docs/design/D7.md`), and the expected finish with a kept reference: the first finish of the print, and after an alert the finish that alert shows. The minute of the nozzle starts again after an outage or a pause; the reference of the finish survives both.
- Time in which Filamentry didn't look is never part of an outage. Every round of the loop stores that it came by, also one that asks nothing because a retry waits or no picture is needed; a round more than `FILAMENTRY_PRINTER_TELEMETRY_STALE_S` later than planned starts the watching again.
- Alerts are judged on the clock of their printer. A provider says with `has_recording_clock` that its times are those of a recording: then the alerts' "now" is the last step that was read, and a step that can't be read opens nothing. Every other printer, the basic demo printer too, is on the real clock.
- **Trying again** (`printer/ingest.py`): 30 s after a failure; a printer without a free connection is left alone for 2, 5, 10 and then 15 minutes, so the slicer gets its turn. A provider says why there is no status with `PrinterObservation.problem` and never waits by itself. "Try now" (`POST /printer/printers/{id}/look-now`) is one look of the app beside the planned ones, which stay where they are. It sends the printer nothing, and is refused while monitoring is paused.
- **Camera pictures** (`printer/picture_rhythm.py`) come every few seconds while a page asks for them, about every 30 s while a print runs that nobody looks at and until 10 minutes after its end, and never while idle. A picture that nobody asked for isn't missing: no alert, no gap. A recording has one per step.
- One answer of a printer is limited in total time and size (`printer/bounded_http.py`), because one worker watches all printers.
- The CC2 provider is off by default and labelled unverified until the owner has tested it on the real printer.

## Module layout

Every API module has the same files. `modules.py` already registers all of them, so a module grows without touching shared code.

| File | Holds |
| --- | --- |
| `contracts.py` | Frozen dataclasses and enums other modules may import. No SQLAlchemy, no HTTP |
| `service.py` | The public functions. Other modules import only `contracts` and `service`; the one exception is `activity/sentences.py`, with the helpers for wording history |
| `models.py` | Its tables, named `<module>_…`. Private to the module |
| `routes.py` | `router`, mounted at `/api/v1/<module>`; request and response schemas in `schemas.py` |
| `jobs.py` | `register(registry)`: job handlers and loops for the worker |

Calls go one way, so there are no import cycles (`core` and `activity` are available to all):

```
imports → library          printer → library, imports, spools, alerts
planner → imports, spools, library, printer, alerts
catalogue → library, imports, spools, planner, printer
filament → spools, printer
ai      → every module's service functions          alerts → (nobody)
auth    → library (only whether it is empty)
```

`catalogue` exists because the library may not call the others, while its page filters by grams, estimates and filament on hand. It has routes and no tables, jobs or rules: a rule about a plate, a spool or a print belongs to the module that owns it. Nobody calls `catalogue`, except `ai`. Undoing a library entry is served by it too, at the library's address: an undo that archives models needs the same check on running prints and the accepted plan as archiving. Archiving and deleting for good go through it too, because only it can see that a model is printing now. It locks the models and holds what running prints contain (`printer.service.hold_running_contents`) before it looks, so that no print is linked in between. The answers of the library that it passes on (`library/schemas_browse.py`, `schemas_names.py`, `saved_filters.py`) are part of the library's public contract.

`filament` is the same for the Filament page: routes, no tables and no rule about grams. It decides three things that need both a spool and its prints: which question comes with a weighing (`filament/questions.py`), what a slot change does to prints, and which prints stand in the way of new plates. Nobody calls it. What is only about a spool itself (adding, editing, its empty weight, thrown away) stays below `/spools`.

A print that ended and waits for its result is not in the library yet. `catalogue` passes it in `LibraryQuery.unconfirmed`, so the filters count it as printed, with the result "Don't know yet", under its printer.

The library learns which materials and colours the slicer files of a model need because `imports` reports them (`library.service.record_filaments`, with every slicer estimate it writes).

The library learns about prints because `printer` reports them (`library.service.record_prints`, which replaces everything about one attempt); it never asks the printer. When not everything on the plate is known it is told that too (`unknown_contents`, for the plate's own model and for every other model with a known part on it), so such a print never reads as "never printed". It only hears about a print whose result the owner knows: "Don't know yet", a result that isn't counted, a merge and a removal take back what was said. A fit verdict given with a print goes the same way (`record_fit`). A demo print gives facts and fits to sample models only, never to a model of the owner.

## Shared contracts

| Subject | Rule | Where |
| --- | --- | --- |
| IDs | UUIDv7, made by the app. Labels, slots, filenames and slicer plate numbers are never identity | `core/ids.py` |
| References | Foreign keys only inside a module. Across modules: a plain UUID column, checked through the other module's service | |
| Grams | `Decimal`, at most 3 places, `NUMERIC(12,3)`; JSON strings such as `"12.5"`. Never a float | `core/quantities.py` (`Grams`) |
| Time | Durations: integer seconds, names end in `_s`. Instants: aware UTC, names end in `_at`; naive values are refused. Local days use `FILAMENTRY_TIMEZONE` | `core/clock.py`, `UtcInstant`, `UtcDateTime` |
| Unknown | `null`, never 0, "" or a default. Totals with an unknown part are unknown; say which part is missing | |
| Origin of a value | `Provenance`: measured, manual, slicer, historical, predicted, observed, simulated. Stored beside the value | `core/signals.py` |
| Live signals | `Reading`: value, `observed_at` and a state: fresh, stale, unknown, unavailable, unsupported, permission_denied. Stale keeps the last value; only fresh may look live | `core/signals.py` |
| Errors | `application/problem+json` with a stable `code`, a readable `detail`, field `errors`, `context`, `about_key` (see "Outcome of a save") and the correlation ID. Services raise a `DomainError`; routes build no error responses. `not_found` is a record that doesn't exist (any more); an address that the server doesn't know is `unknown_route` | `core/errors.py` |
| Transactions | One per request (`SessionDep`), committed before the response is sent. Services never commit | `core/database.py` |
| Lock order | The planner's own lock and its projects, then prints, planned runs, slots, spools and models, each in ID order. A transaction about several of them locks them up front (`spools.service.lock_for_settlements`, `library.service.lock_models_of_prints`), so two requests never wait for each other in a circle | |
| Repeated requests | Every request that creates or changes something carries `Idempotency-Key`; the key is looked up before everything except the session, and `run_once` returns the first result. Whatever can refuse a request because of the present state belongs inside `run_once`, so a repeat isn't refused. The same key for a different request is a 409. Exceptions stand with a reason in `tests/test_core_save_routes.py` | `core/idempotency.py` |
| Saves without an answer | The page asks for the outcome by the key: done, refused, working or closed (below) | `core/idempotency.py` |
| Repeated events | A natural key with a unique constraint (`finding_key`, `event_key`, `observation_key`), inserted with `ON CONFLICT DO NOTHING` | |
| History | `activity.service.record(session, ActivityEvent(...))` in the same transaction, with the finished `sentence` as in `docs/design/D9.md`, "What is written down". Actions are named `<thing>.<past tense>` (`spool.weighed`); `changes` is `{field: {from, to, unit}}`, without a unit where there is none. Entries are never rewritten (see "History" below) | `activity/contracts.py`, `activity/sentences.py` |
| Correlation | One UUID per logical task, in `X-Correlation-Id`, jobs, history and logs | `core/correlation.py` |
| Two devices | Editable records use `VersionMixin`; an edit sends the `version` it read, and `check_version` answers 409 `changed_elsewhere` | `core/database.py` |
| Jobs | At least once, with a lease, retries, cancellation and independent lanes (default, parsing, ask, detection, planning, background). A handler is safe to run twice, uses short transactions and calls `checkpoint()` between the steps of long work, or `report_progress()` within one; a job that does neither for 30 minutes counts as hung and restarts the worker. The worker renews the lease beside the job, so another one takes over within about a minute after a kill, never earlier. Stops, kills and database outages cost no attempt. After an outage the job goes back in the queue as soon as the database answers. After 5 lost runs in a row (kills and outages) the job ends as stopped, not as failed work. A `dedupe_key` merges requests while a job waits; a request during its run is done afterwards | `core/jobs.py` |
| Lists | `Page`: items, total, limit, offset | `core/pagination.py` |

## Models, parts and plates

```
model 1─n part 1─n revision            fit verdict, files and prints belong to a revision
model 1─n plate n─m revision (copies)  one plate can hold several parts, one part can be on many plates
```

- **Part:** something printed as one piece that can be replaced on its own. It has a name, a quantity per finished model and a kind: `needed`, `test` (a test print) or `optional`. Mesh components inside one file (the two halves of the sleeve) are not parts; a design cut into separately printed pieces has one part per piece.
- **Simple models** have one unnamed part, created with the model. The API marks them (`is_simple`) and no screen or message mentions parts.
- **Revisions** belong to a part. A new revision of one part changes nothing for the others. Exactly one revision per part is **in use**: the one the owner chose, otherwise a confirmed fit, otherwise the newest that has not failed. Adding a revision without using it stores the current one as the owner's choice, so the new one never comes into use by itself. A model is proven when every needed part has a revision with a confirmed fit.
- **Files** belong to one revision, or to the whole model (a slicer project with all parts).
- **Plate contents** are revision + copies. Objects that match no part are listed as unassigned until the owner links them. A plate prints the revision in use of each part, so when another one comes into use the plate holds that one. Its figures then "hold an older version" (`holds_older_version`): they were made for another revision than the plate has now, and it cannot be planned until a new slice is attached or the owner allows the old version for that project. When nobody knows what is on a plate, its contents are "not set", never empty. An attempt stores this as `contents_known`: false means that its contents list only what is known, possibly nothing, also when the file has objects that nobody linked yet. Changing the number of a known part leaves it false, until the owner says that nothing else was on the plate (`is_everything`). Such a print counts as unknown for its model and its project, never as 0 good copies.
- **Which part an object is.** An import links an object by itself only when that is certain: the link it already had still fits its shape, or one group of objects can only be one part. Everything else is a parts question that keeps names and copies, whatever was answered before. A part can be proposed there, never applied. An answer about a new version or a new part doesn't say which objects are copies of one part.
- **Late answers.** The newest upload decides what a project looks like, not the newest answer; whether it is the project of a plate is another question ("Which figures count"). A file whose project was changed by a later upload is stored as a further project beside it, and a revision it adds doesn't come into use by itself: the app keeps the current one in use until the owner chooses or adds a revision. A verdict alone switches nothing (D2, "Revision in use"). A parts answer counts for every object that no later file linked or gave another shape, and settles the other questions about those objects.
- **Results** are counted per part revision: good and failed copies per attempt. The completion form suggests all good after a success and none good after a failure; nothing is stored before the owner confirms. A good copy can be marked failed later: progress drops, grams stay. An attempt keeps the plate contents it was printed with.
- **Progress** belongs to a print project (`planner`): needed = quantity × number of models (a test print is needed once per project, however many models it makes), and per part printed, failed, planned and to do. When a part gets a new revision, the owner chooses per project: keep the printed copies (they count) or print again (they stay in history). Test and optional parts never keep a project open; a test part can hold plates back through a fit gate.
- **One project per copy.** A good copy counts in the project of its planned run only. Moving a spare to another project is an explicit action with history.
- **Colours per part** are defaults on the part: accepted colours, and at most one group per model of parts that must share a colour (hidden frame black or white, visible panels uniform). A project copies them when it is made and can change them; from then on the project decides. A plate allows only what all its parts allow.
- **Merging and splitting.** Parts merge only when they have the same shape; their revisions and history come together. A part splits only before its first print. Both are recorded in the history.
- **One part again** uses a plate that holds only that part when there is one. Otherwise the app names what else the plate would print, or advises a new slice in OrcaSlicer.

The NAS enclosure is the reference case: 12 plates, the drive rail on four plates (two per plate, eight needed), the nut holder optional, plates 01 and 02 test prints, plate 06 with hood and grille.

## Plans, prints and filament

These records stay apart, because each can exist without the others:

| Record | Owner | Meaning |
| --- | --- | --- |
| Plate estimate | `imports` | Grams per channel and seconds, from a slicer, by hand or from the last good print, with the plate they were made for. Needs no slice |
| Planned run | `planner` | One plate, one copy, once: what the owner intends. Owns the reservations. A retry is a new run |
| Observed job | `printer` | What the printer reported. Its external ID can be missing or reused |
| Attempt | `printer` | One real try: observed, logged by hand or imported. May link to a planned run, and the link can be undone |
| Settlement | `spools` | The usage the owner confirmed for an attempt. Numbered; the latest counts |

- **Result.** `Attempt.state` is what the printer said and `owner_result` what the owner says; `printer/results.py` says which counts. A print logged by hand has no printer to contradict, so its state follows the owner. "Don't know yet" books typed grams and counts nothing else.
- **One way to book.** Only `printer.completion.confirm` settles usage. Merging, removing and undoing call `void_usage` and never settle anything new. It first locks every spool, so two saves about what may be one print come after each other and the second sees the first. Every condition is checked again under the lock when saving: whether it still prints, an open question, a changed spool, a weighing, the version and the `basis` (a fingerprint of what the form was filled with, 409 `form_changed`). A preview is the save itself, taken back.
- **Which print a status is about** (`printer/print_identity.py`): the printer's own identity decides. Without one: the same name, an elapsed time that didn't go back, and after a gap a calculated start before the last time it was seen printing. The elapsed time is the printer's total less its time left, so it also falls when the finish moves later; that alone is no other print unless the percentage fell too. What doesn't fit is a new print, marked `possible_duplicate` when the name is the same or missing and the printer wasn't seen idle in between. Nothing is linked by itself, except by the planner through `printer.service.link_by_itself`.
- **How the start is known** (`Attempt.start_is`): `seen` (at most 30 s after the printer was seen without it), `range` (at most 5 minutes, `started_after` to `started_at`), `first_report` (it said 0 %) or `already_printing`. Only the first and third with an end that was seen give a duration; else it is "at least".
- **"The same print?"** is asked for a hand-logged and an observed print of the same kind that overlap, and for a second observed print that may be the first one. The answer "two prints" is kept per pair (`printer_print_pairs`). While it is open, an observed print can't be confirmed (`same_print_open`), and of two results only the first one saved is booked.
- **A result that isn't counted** (`waiting_result`) is a whole saved form that books and counts nothing; its print holds its spools like any unconfirmed one. `waiting_because`: `same_print` (booked when the last question is answered or gone, unless a swap or a weighing came up since it was saved), `changed` (that happened; it waits for the owner) or `merged`. Only a save with filament lines books a `changed` or `merged` print with saved lines: other times, a result alone, a removal or putting back keep them. While any question is open, other times book nothing either.
- **Merging** never confirms, at whatever moment. The observed print stays, of two observed ones the first, and the other address leads to it. What both booked goes back, pieces and fits stop counting, the plate waits again, and one of the saved results becomes the proposal in the form. A print logged by hand that waited only for an answer about the print that is gone is booked in the same step.
- **Removing** hides a print logged by hand (`removed_at`), takes back its usage and frees its plate. Putting it back books it again, and counts as saving it last: with an open question it isn't counted. Undoing the logging of a print hides it in the same way, so it can be put back too. The library never counts a hidden print.
- **Undo right after.** Confirming, logging, accepting, linking, merging, removing, new times and "two prints" each keep a step with everything their prints had (`printer/undo_steps.py`). `POST /printer/undo` puts all prints of one step back, or none when one of them changed since, or when another print that may be the same one is counted by now. Grams go back through `void_usage` and are booked again through the ledger, so a later weighing stays right.
- **How a print ended.** An end the app saw is one moment. After a loss of contact it is a range: last seen printing (`ended_after`) and the first report after it (`ended_by`); `end_seen` tells the two apart. A print that just disappeared (idle, or another print) always has a range. Only an end that was seen gives a duration.
- **What happened during a print** (`printer_stretches`, read with `printer.service.stretches_of`): no status (30 s or more), no picture (more than 60 s between two good ones), a pause at the printer, a time that Filamentry didn't look, a sudden change and an error code. One row each, written when it begins with the last good moment as its start, and extended while it lasts, so a restart, a repeat or a second worker adds none. They stay when old observations go. What ended during a gap lasted at least until the last status before it.
- **The last camera picture of a print** lives in its own folder (`FILAMENTRY_PICTURES_DIR`, `/data/pictures/prints`), never in the cache, because it can't be made again. Saving it doesn't change the version of the print. A disk that fails costs the picture, never the status.
- **Clocks of a printer.** `printer.service` has three. `present_moment` is "now" for live readings and pictures. `current_step_moment` is the step the recorded demo is at, for counting the AI's looks: it stands still while no step is read and goes back when the recording does. `furthest_moment` is the latest moment the recorded demo reached since it was loaded, for slot changes; it never goes back. For a real printer all three are the server's clock.
- **Reserving.** `ceil(grams × factor + fixed)` per plate and per colour channel (default 1.08 and 3 g). The factor, fixed grams and scope are stored on the schedule revision. The margin is never consumption. Accepting a plan reserves; what-if plans write nothing.
- **What is free** has one rule, `spools/free_filament.py`. It compares every print with the last absolute amount of the spool (a counted weighing, or typed grams). Nothing it says is stored: a hold, "at most" and "already in the weighing" follow from the rows at every read, so an undo brings a hold back by itself. `SpoolStock.available_g` is what a new plate may use, and is 0 while a print holds the spool whole; nobody subtracts reservations again.
- **How spools learns about prints.** `printer` reports each print whole with `spools.service.report_print` (`spools/print_contracts.py`): times, whether it ended, and per filament the slot and the current estimate. `spools` works out which spools that means from its own slot history: a spool put in a used slot during the print joins it, and for an unknown slot every spool of the same kind that fits may be the one. `printer/filament_use.py` is the one place that makes such a report. It is called after every change of a print (start, end, link, log, merge, confirm, remove, put back, undo, another slot, a status that comes back). The spools that the owner named in a form count too, also while its result isn't counted. It is also called before a planned run is linked, and the worker sends all open prints again every minute, because an estimate can become old while a print waits. Whoever is about to rely on what is free, such as accepting a plan, calls `printer.service.report_open_prints` first. For a merged print the report also names the records that went into it, and which of them are only a later part of the print (`later_part_ids`). `spools` keeps which spools the form showed when the owner confirmed and which of them got grams, so a corrected slot start can open one more line on a confirmed print, until the owner gave grams for that spool once. For a print logged by hand the spool on the line is the answer for every slot change that was entered by then (`Attempt.known_when_named`); only a change that is entered afterwards brings another spool, also the same spool put in again. `spools/logged_uses.py` has that whole rule. For a confirmed print of the printer, the undo of a slot change books an open line for a spool that was in its slot for longer than the slots said before the undo (`spools/undone_slots.py`). The worker also looks every minute at each print that has an open line in the ledger. A transaction about several prints holds all of them (`hold_prints`, or `also_hold` there) before its first report, because a report can lock spools. **Known limit:** only the recorded printer names the slots of a job. The Centauri Carbon 2 says which slot is active now, and that doesn't tell all slots of a print in several colours, so any own spool that fits may be the one while it prints. The slots are noted one by one (`printer/used_slots.py`), and count once the print ended and there are as many as its plate has filaments.
- **The copy of a print.** An attempt keeps its confirmed lines and whether they are complete, always copied from the ledger. A weighing, a slot change or an undo can change that without `printer` doing it, so its caller calls `printer.service.read_open_usage` afterwards.
- **A question can't be passed by.** Saving a weighing works out its question again under the locks. Another one than the owner answered or saw gives 409 `question_changed` with the new preview, and nothing is stored. The page sends back every print that its preview named (`seen_attempt_ids`), so an ended print that it never showed is asked about first. "After it ended" counts for that weighing only: until the end of the print is known, the next one asks again. A preview is the save itself, taken back.
- **A weighing with a print** ("Yes" on "Save the 44 g with that print?") is one request with an entry of the spool and one of the print. Undoing either one undoes both: `printer.service.undo_with_print` goes before `spools.service.undo`, as `POST /filament/undo/{event_id}` does.
- **Deducting.** Only when the owner confirms. Until then the reservation waits in full (`awaiting_settlement`). The ledger is the source: a print shows the lines its settlement returned. Confirming the same lines again changes nothing and leaves no history entry (the history of the spool lists it as "Already recorded"); any other line (grams, spool, channel, origin, or the part used after a weigh-in) needs `corrects`, else 409 `already_settled`. One confirmation is one event of that print: the ledger's when the usage changed, otherwise `attempt.updated`. What the same form also changed (outcome, counts, fit, note) goes with the settlement as `PrintChanges` and stands in that one event: its words, items, old and new values, facts and `ends_undo`. Copies, outcome and notes can change without it.
- **Weigh-ins are anchors.** Balance = the latest weigh-in + entries that took effect after it. Usage that ended before the weigh-in is history and does not change the balance. When the order is unclear, ask: a settlement says what came off after the weigh-in, or that nobody knows. A weigh-in has the time to show (`measured_at`) and its place in the history (`place_at`), which differ for "before the print started" and on a sample spool. One without a known empty weight, or of which the owner wasn't sure, is kept and doesn't count.
- **Taking back.** `void_usage` (merge, remove, undo) is a numbered settlement without lines: the grams go back at the time they were booked, nothing is confirmed, and the next settlement starts anew with its own times. `undo` takes back every other entry of the module.
- **Cost.** A spool has one optional purchase price. Changing it is a correction, so the cost of every print from that spool follows. No price, or no grams: unknown, never 0.
- **Spool codes** (such as B-07) are never reused, also not after a spool is retired.
- **Demo prints** do everything an own print does, on sample spools only, and an own print uses own spools only. Which kind a print is, is decided once, when its record is made (`printer/print_kind.py`), and stored as `Attempt.simulated`: a print of the recording, or one logged by hand for a sample model while the recorded demo is the source. Its alerts, pictures, spools and library facts all follow that, never the printer. A demo print can only be linked to a sample model. The spools refuse the other kind on every route: confirming, correcting, moving, reserving, choosing the spool of a print and linking to a plate, and in a slot when the caller says whose printer it is (`demo_print_own_spool`, `own_print_demo_spool`). Until a print is reported or confirmed nobody knows its kind, so report it before `link_run`: a plate of the other kind is refused then (`other_kind_of_plate`).

## Filament on hand

Whether a model can be printed with the spools there are, without a schedule (`docs/design/D1.md`, "Fits filament on hand"). `planner.service.check_models` is the one answer; the page never adds up grams. A needed part or piece that isn't found on plates with known contents gives "Can't tell", never "fits", also when another plate holds something nobody linked.

- **What a model needs** (`planner.service.model_needs`): every plate with the revisions in use, once, or as often as its parts need: a plate with one piece of a set of 3 counts three times, and a plate with several parts follows the one that needs it most. Grams for sorting and lists count every print. A needed part without a revision makes the total incomplete, and so do too few pieces on several plates: the total says how many pieces it doesn't count, and "can't tell" names the first part that is short, unless there isn't even filament for every plate once, which is "doesn't fit". A plate with only optional parts can be left out, a test print can't. Grams come from the slicer, else from the owner, else from the last Good print divided by its copies (one-part models only).
- **Whether an estimate counts** is decided in `imports/estimate_state.py` alone, see "Which figures count". Only a current one can fit. That only the time is missing says nothing about filament, so `PlateFacts.estimate_state` leaves it out. It also gives figures that couldn't be compared as `old`, until the planner has a reason of its own for them.
- **What is free** is the rule of `spools.service.what_is_free`, read with `free_filament`: a new plate gets `new_plates_g` and nothing else. The planner only adds which print is in the way, and what could be free once that one is settled. A print outside the plan holds the grams of its linked estimate; without those the whole spool is in use. The number of a filament on a plate is never taken as a slot: while the printer doesn't say which slots a print uses, every spool that matches a filament of its plate may be the one. A demo print holds sample spools only, any other print the owner's own.
- **Three answers.** Unknown things (a spool that was never weighed, an unknown slot, a print that isn't confirmed) first count as nothing. "Doesn't fit" is only said when the model wouldn't fit either if all of them turned out well; in between nobody can tell, and the first reason in D1's order is given.
- **Time.** One request checks for 10 s at most, whatever it asks: `planner.service.SpoolCheck` holds the time limit and the spools, read once. A model that isn't done by then can't be told (`check_ran_out`); the others keep their answer.
- **Slots** (`spools.service.slot_states`): spool, empty or unknown, for the slots that the printer last reported, those that the owner filled in and the spool holder. A printer that never reported its slots says so (`SourceState.has_unreported_slots`), and then any spool can be in one. `printer.service.source_state` says which printer is followed and what time it is there.

## Plans

What a plan must do is in `docs/design/D5.md`; this is how the code is divided. Routes that aren't built yet answer 501 `not_built_yet`, never made-up data.

| Where in `planner/` | Holds |
| --- | --- |
| `plan_contracts.py`, `plan_models.py` | The states, codes and facts that the parts below share, and their tables |
| `plan_store.py` | The one place that writes and reads whole plans, and the planner's lock |
| `problem/`, `calculating/`, `explain/` | The question for the engine, the calculation, and what the answer says to the owner. Also `start_now.py` and `spool_choices.py` |
| `accepting/`, `removing.py`, `versions.py` | Accepting with all its reservations, undoing that, removing the plan, earlier versions |
| `builds/`, `draft.py`, `fit_checks.py`, `add_models.py` | Projects, pieces and everything that changes what to print |
| `follow/`, `marks.py`, `reminders.py`, `plan_alerts.py`, `calendar_file.py` | The accepted plan while it runs. It never changes by itself: only its times move |

- **A proposal reserves nothing.** Only accepting does, for every line of the plan or for none. At most one plan is accepted and one proposal is open; the database guards both. A stored plan never changes, except for its state.
- **A planned print keeps its ID** from plan to plan, because reservations, prints and "already had" hang on it. A version has its own copy of what it planned, so it can still be read when the print has left the planning list.
- **A pin belongs to a plan**, not to a project. It stands in the plan's own `draft`, and each new plan takes over the pins of the accepted one (`NewPlan.draft`).
- **Made with.** Each plan keeps the settings it was calculated with and their version. `preferences.leftovers_go_first` compares that version of the accepted plan: "Avoid small leftovers" goes before the nearest order when the owner switched it on after that plan was made, and accepting a plan made since ends that. Nothing else has to be cleared.
- **What a plan rests on** (`PlanBasis`) covers the draft, the settings, the projects, slots, figures and prints, and the stock number of every spool that was looked at, also those it doesn't use. It is worked out again under the planner's lock before anything is saved.
- **Lock order.** The planner's lock (`plan_store.lock_planner`), project rows, prints, planned prints, slots, spools, each in ID order. Code that holds a print or a spool never asks for the planner's lock.
- **Hearing about changes** (`listening.py`). A listener only marks the session. Right before the commit that becomes one waiting job, `planner.follow`, when there is a plan or a proposal. Not earlier: all transactions share that job, so adding it makes the others wait, and one that still has to lock a spool could then wait in a circle. A round every minute does the same for what nobody announces: time that passes, a new spool, a changed slot.
- **The solver has a lane of its own** (`planning`). `planner.follow` runs in the default lane, so a change is heard while a calculation runs.
- **Never stored:** what is free, how far a project is, the status of a row, a forecast. Those are worked out at every read.
- **Tests** start from `tests/planner_scene.py`: the enclosure of the design at five moments.

## Which figures count

The rule is "When figures count as current" in `docs/design/D3.md`; this is how the code is built. Everything that decides lives in `imports/figures/`, without a database or a clock: facts go in, a verdict comes out.

- **Asking.** Other modules ask `imports.service`: `counts(plate)`, `estimate_states`, `figure_sets` (all sets of a plate with state and place) and `compare_for` (another revision, copies, filament, printer or nozzle for one print). `states_of_known_grams` is for a print that is running or not confirmed: whether the grams that are known count, also without a print time or without the grams of another colour. The holds, the form and accepting estimates read that one. `figures_for_new_plan` is the only function that gives grams for a **new** reservation, and it gives only current ones. The one exception is a plate that the caller names as waiting for its new slice (D5, board K7): its old grams come marked as a placeholder. `imports` knows no plans and no reservations, so nothing here changes an accepted plan.
- **The state is worked out at every read, never stored.** A set of figures keeps what it was **made for**: shapes, copies, filaments and the settings of the 26 rows in `figures/rows.py`. It is compared with the plate now. Reasons are codes with values; the web app makes the words.
- **An answer fills in only what it says.** "Yes" to the shape question adds the shape, a named colour goes to the one file it is about, and contents said for the first time go to figures from before that. Everything else stays a difference or unknown. A filament that the plate surely uses and that typed figures leave out gets a line with unknown grams, so they are incomplete.
- **Events are the source.** `imports_plate_events` is append-only, one event for each thing that happened to a plate (E1 to E23), in the order of its number. Their sum (project per combination of revisions, open questions, changes made in the app, place of every set) is stored in `imports_plate_states`, so a list needs a fixed number of queries. An undo marks the events of one task as taken back and adds up the rest again, so later changes still count. `file_moved` and `file_deleted` write the entry in the history themselves. The undo of a move also puts the shape files of the revisions back; moving the file itself, and undoing that, is up to the caller. A deleted file has no undo. When a file became the project by itself, its undo is an event of its own (`ProjectKept`): the file and its figures stay, and while the event stands that file has lost, whichever file is the project. Every route that can bring another project (a file that joins or moves, reading again, an answer) compares the project before and after (`figure_takeovers.between`), so each one gets its entry with an undo. `change_plate` writes the settings and the copies as two entries, each with its own undo.
- **Place.** One set per plate and filament is in use, others stand beside it or are in the history. `imports_figures` has one row per set; `is_in_use` marks the one for the filament that the plate has now. The current slice is that of the figures in use.
- **What is on the plate** has one owner, `figures/contents.py`. What the project, or else the owner, said is kept as it was said; parts, links, the revision in use and the copies set here lie on top of it, and the contents are worked out from those. The copies of a part are shared by its objects. When that gives no whole numbers only the total is known: such a part is never the same as one with shapes.
- **Made for stays.** An event that says what figures were made for (typed, ticked, "Yes" to the shape, or the first name for something unknown) carries the plate of its moment; `fold.recorded` adds it once. So an undo works out the plate again, and never what the figures were made for. Without that plate the figures never become current.
- **Catching up.** Parts are linked and revisions come into use outside the events of a plate. `figure_catch_up.py` compares what a plate knows with how it is. A write stores what was missing first; a read only applies it. A link, a merge or a split is told as such (`PartsLinked`) and never as a number of copies, which would outlive an undo. A revision that goes to another part was split off only when the plate never knew that part; the parts that are merged into those of the plate are told too, so undoing a merge is never taken for a split.
- **The project of a plate** is a 3MF with its shapes and settings, never a sliced file, per combination of revisions. Only that file changes what is on the plate. When the save dates don't tell which of two files is the project, nothing changes until the owner answers (`answer_project`).
- **Shapes.** `imports_revision_shapes` notes which files hold the shape of a revision. A file never changes that shape by itself (`shape_given` does). Two shapes are equal when their fingerprints are, or when `imports_shapes.same_as` says so: ask `shapes.same_shape`.
- **Totals and searches** treat figures that don't count as unknown. The amounts of a `.gcode` with several filaments leave out the colour-change waste (`colour_change_waste`), so they are used per colour and never added up.
- **Not checked with a real OrcaSlicer file:** `ASSUMPTION(orca-setting-names)` in `parsing/orca_names.py`, `ASSUMPTION(orca-save-date)` in `parsing/moments.py`, `ASSUMPTION(paint-slots)` in `parsing/model3mf.py` and `ASSUMPTION(orca-sliced-content)` in `parsing/container.py`. Each stands in one place.

## Watched folder

What the owner sees is in `docs/design/D3.md`; this is what the code goes by.

- **States** (`imports/watched_disk.py`): `not_scanned`, `available`, `unavailable` (out of reach, or empty while files had been added), `other_disk` (waits for the owner to confirm the folder) and `checking` (confirmed, first check not done). Unless a check finds the folder available, no file is read, marked missing or changed.
- **Which disk:** the device number, the top folder's number and the file system's ID. Another identity asks nothing when the list is complete and every file that was added or is a known copy is in place with the same size and time, because Btrfs and network shares can get a new device number at each mount. Limit: XFS, FAT, exFAT and some network shares have no ID of their own, so a disk swapped there for one with the same numbers isn't noticed.
- **Following a moved file:** only when the whole folder could be read, the new path has no import of its own that waits, exactly one other record has the same bytes and it is an imported file that is gone, and no file that wasn't read or was left out has those bytes too. Otherwise the file becomes a known copy and the owner chooses the new place.
- **Missing** after two checks in a row. "Use new place" only works while the folder is available; "Forget" always does, and clears the missing mark in the library.
- **One check at a time** (a PostgreSQL advisory lock); a second one does nothing.

## Demo data

- `GET /api/v1/printer/demo-state` answers whether sample data is loaded (until there is a seed: `FILAMENTRY_DEMO`), which printer source is on (`demo`, `cc2`, `off`) and whether the "Demo" marks show. It lives in `printer/demo_state.py` until a demo module takes it over.
- **A demo print** is one that was stored as such (see "Demo prints" above).
- **Marks** show with an own printer or none, and beside the recorded demo once a print of the owner's own exists. They don't depend on sample data being loaded, because recorded prints and alerts outlive it. Own models, spools and plans don't switch them on yet.
- Prints, printers and alerts say `is_demo`. An alert about a print follows the print; one without a print follows its printer.
- **Which spools a model uses**: a sample model uses sample spools while the recorded demo is the source, otherwise the owner's own; an own model always the owner's own.
- **The bell** leaves demo alerts out while the own printer is the source; the lists keep them.

## History

An entry is never rewritten, so it stores its finished text, and nothing that can change later.

- **The sentence** is made by the server when the entry is written, and stored as typed parts: text, a link to an item, a bold name, a suggested tag and an accepted tag. So is the line under it (`detail`). A module writes a template, `sentence=t"Weighed {spool}"`; what stands between the braces is data, never markup. A link holds the kind, the ID and the name of that moment, a spool always with its code, and is added to the items of the entry. The page adds only "Demo", the undo part and the time. Text that is too long is cut off, never refused.
- **Stored too:** the action code, facts and old and new values (for filters, undo and tests; no text is made from them), a plain `summary` made from the parts for search, the linked items (kind, ID, name and spool code at that moment, and the item's own sentence and line for its own history where they differ), who (`owner`, `ai`, `app` for Filamentry, `connector` for the printer), when it happened, when it was recorded (always the real clock, `recorded_at`), the outcome, and `sample` for what came with the demo or the recording.
- **Worked out on reading:** the topic (from the action and the target, `activity/topics.py`), the `result` (the outcome, or `undone` or `corrected`) and the undo state: `possible`, `undone` by an entry, or `impossible` with a reason code and, when a newer entry stands in the way, that entry. `not_offered` means that nothing about undo is shown.
- **Undo rule.** The module that records an entry says whether it can be undone and which values must stay as they are (`UndoRule.depends_on`, such as `spool.anchor:<id>`). An entry that changes such a value names it in `ends_undo` with a reason. An undo changes those values too, without naming them: an entry can be undone while every value it depends on is still the one it left behind. Without a rule there is no undo.
- **A decision on a suggested tag** that the library records returns its entry. Undoing it brings the suggestion back as suggested. Accepting a tag that the model already has changes nothing on the model and offers no undo.
- **Undoing** is done by the module that owns the value, and adds an entry with `undoes_event_id`. It calls `activity.service.require_undoable` first, which refuses a second undo (409 `already_undone`) and one that came too late (409 `cannot_be_undone`), and compares the present value itself. An undo can be undone; the first entry can then be undone again. A better value for an earlier entry is a correction (`corrects_event_id`), not an undo. `activity.service.undo_text` gives the words ("Undid …", "Put back …"), and the entry is linked to the items of the first one.
- **Every action has its sentence.** `tests/test_activity_sentences_registry.py` reads the recorded actions from the source and fails for one without a typed sentence. Only the few whose row in D9 has nothing to link may be plain text.
- **One change is one entry**, and a repeat adds none. When a module changes something of another module as part of its own act, the owner of the act writes the entry:
  - The other module's function gets `record_event=False` and writes nothing: `library.create_model`, `attach_file`, `mark_file_missing` and `record_fit`, and `spools.settle_attempt` through `Settlement.record_event`.
  - The entry then also ends the undo of what the other module changed. The names come from that module's service, asked before the change: `library.values_changed_by_fit`, `alerts.values_changed_by_result`, `library.revision_unused` and `imports.plate_unused` (a print uses its plate and revisions).
  - Accepting a suggestion of AI is the one act with two entries, both steps of the group of its request (D9): what you accepted, with the old and new value, and what the app then added (`ai.proposal_applied`). Neither has an undo in the history: that is done on the model, or in the message right after accepting. Only a tag that AI added by itself can be undone from its entry. In a group for several models every step names its model, because the title only has their number.
  - A confirmation with grams is the entry of the ledger, so the printer module works all of this out before it settles (lock order) and passes it in `PrintChanges`.
- **Several prints at once.** Accepting all estimates is one entry (`ledger.consumed_together`), only about the prints that were saved. The result and the settlement number of each print are in the facts of its item, so a later change of one print corrects this entry.
- **Several models at once.** Files of a watched folder that were accepted in one step have one entry, "Added {n} models", written when every accepted file is dealt with. Which models that step added is remembered when a file is copied (`added_model_id`). A single model, and a file that could only be read later, have the entry "Added {model}". In the history of each of several models it reads as if that one was added alone (`library.added_model_item`).
- **By itself.** What a file changes while it is read is done by the app: `Attached {file} to {plate}` and `Linked shapes of {file}`. The same change after an answer is the owner's. A file is attached when the plate goes by it from then on, also when no figure changes; figures that stand beside the ones in use attach nothing yet.
- **No entry.** Deciding about filters that AI proposed from a question changes nothing, so it isn't written down. The app has no action that only closes an alert.
- **Merging two prints.** The entry never counts as the result of the print, because a merge confirms nothing.
- **Another value kept.** A change request can say which values the owner didn't keep when a field had changed on another device (`not_used`). `activity.kept_values.record_kept_values` writes the entry beside that of the save, in the same transaction.
- **Undo in the message only.** Confirmed, accepted, logged and merged prints can be undone right after, not from the history.
- **Slots.** Only the caller of `spools.assign_slot` and `clear_slot` knows the prints: `running_print` is linked to the entry, and `moves_print` is the print that moves with another start time. Record the move of that print first, or the undo of the slot entry ends at once.
- **Lists.** `GET /api/v1/activity` gives single entries, `/activity/groups` one group per request (correlation ID) with its steps, oldest first; a group matches when one step does. Repeating a filter parameter widens it, different parameters narrow.

## Changing the database or the API in parallel

- **One Alembic head.** The chain `0001_core` … `0009_ai` holds one reserved revision per module. During the first build, the module's owner fills in its own revision and touches no other. Development databases are recreated (`wt:rm`, or `down --volumes`) when a revision changes. After the first release these revisions are frozen; from then on each change adds a revision at the end, one at a time.
- **Generated contract.** Parallel slices don't commit `services/api/openapi/` or the generated web types. They check with `npm run check:changed -- --slice`; the integration branch regenerates both after each merge.

## Contracts between the API and the web app

- **Session.** `GET /api/v1/auth/session` returns `{state: "setup_required" | "signed_out" | "signed_in", auth_enabled, expires_at, csrf_token, …}` (the other fields are below) and never fails when signed out. `POST /auth/setup {setup_token, password}`, `POST /auth/sign-in {password}`, `POST /auth/sign-out`, `POST /auth/change-password {current_password, new_password}` return the same shape, as does `POST /auth/sign-out-everywhere`. Failed attempts are delayed per client address (up to 30 s) and over all addresses together (after 20 failures, up to 5 s); there is no lockout and signed-in devices are not affected. The session is an `HttpOnly`, `SameSite=Strict` cookie; every request that changes something also sends `X-CSRF-Token`.
  - Always: `insecure_transport` and `insecure_cookie`, so the UI can explain a sign-in that cannot work over plain http, and `https_address` (`FILAMENTRY_HTTPS_ADDRESS`; null when it isn't set or isn't an https address).
  - While setup is required: `setup_reason` (`first`, or `reset` after the reset command took a password away) and `setup_code_kind`, where the code is found: `log`, `reset` (printed by the reset command) or `fixed` (`FILAMENTRY_AUTH_SETUP_TOKEN`).
  - While signed out: `restored_from`, the time of the backup that was put back, until somebody signs in.
  - While signed in: `signed_in_since`, and `other_sessions`, how many other devices are signed in.
  - `POST /auth/change-password` adds `sessions_ended`, how many other devices it signed out; null in the answer to a repeat, which changed nothing.
- **Setup and a new password without an answer.** `POST /auth/setup` and `POST /auth/change-password` require an `Idempotency-Key`. A repeat of one that finished answers 200 with the state of this browser, changes nothing and never signs anybody in, whatever password it holds: nothing typed, nor a hash of it, is stored with the key.
  - A password change is looked up like every save (below), after signing in again when its session has ended.
  - Setup is looked up with `POST /auth/setup/{key}/outcome`, without a session: `{state, problem}`, with the states of "Outcome of a save". It knows only the keys of setup; every other key reads `closed`. Once a password exists it stores nothing.
  - Anybody on the network can ask it, so at most 1000 keys of setup that saved nothing are kept, for a day at most; the oldest make room for new ones. A finished setup and one that still runs are not among them and stay known. What remains: a stranger who asks about 1000 other keys makes the server forget an earlier refusal or `closed`. The look-up then says `closed` without the reason, and a first request that was still under way with that key and the right code could finish setup after all; the look-up then says `done`.
- **Outcome of a save.** `POST /api/v1/system/saves/{key}/outcome` (signed in, with the CSRF token) says what happened to the request with that `Idempotency-Key`: `{state, result, problem}`. The page never works it out from the thing itself.
  - `done`: saved; `result` is the stored answer. It can be empty or only an ID, so read the thing afresh.
  - `refused`: `problem` is the refusal, as in an error answer.
  - `working`: not finished yet; ask again. It can also mean that the key is just being looked up by another tab or request.
  - `closed`: nothing was saved, and there is no refusal to show. It is also the answer after a 401, 403, 429 or 5xx under which nothing was stored, because those are not kept.
  - A refusal ends the key at once, and so does `closed`: the key can never save anything after that. A late request gets 409 `request_closed`, and trying again needs a new key. The look-up still gives the reason.
  - A mistake in a field (422) is kept too, with field names and messages but never the typed values, and never for the routes under `/auth`.
  - Asking is not reading, it closes keys. During an upload, count the waiting time from the moment the last byte was sent; the server only knows about a request once it has all of it.
  - Results and refusals are stored, so they hold no secrets. Signing in and out take no key and store neither; the session tells. Setup and a password change store that they finished, with an empty result, or why they were refused.
- **Error answers and the key.** `about_key` in every error answer says whether it settles the key of that request.
  - `true`: nothing was saved under the key and nothing will be. For a refusal of the change itself (that is now kept with the key) and `request_closed`.
  - `false`: the answer proves nothing about an earlier try, so keep the key and look it up. For 401, 403 without a valid CSRF token, 429, every 5xx, `idempotency_key_reused`, a refusal that could not be kept, and requests without a key.
  - 500 `internal_error`: this try itself may have been stored, because an error can follow the commit. Never read it as "not saved".
  - 503 `database_unavailable`: the database was away before this try stored anything. An outage during the commit is a 500.
- **Preview mesh.** Binary glTF (GLB) made by `imports`: one named node per component, coordinates in the file's own units with Z up, and `asset.extras = {"unit": "mm" | null, "up": "z", "simplified": bool}`. Served by the library at `/api/v1/library/files/{stored_file_id}/preview` and `/thumbnail` with an `ETag`; 404 with code `preview_not_ready`, `preview_failed` or `not_found`.
- **Uploads.** Routes that take files are named `/api/v1/<module>/uploads…`. Only those accept large bodies; the proxy limits all others to 1 MB.
- **Printer status.** `GET /api/v1/printer/status` has the facts for the header (null without a printer); the page makes the words. `PUT /printer/printers/{id}/monitoring` takes `paused_until`, or a `length` (`hour`, `morning`, `until_on`) of which the server works out the end: watching then goes on by itself at that moment.
- **Printer page.** `GET /api/v1/printer/page` says which row of "What the Printer page shows per state" (`docs/design/D6.md`) applies, with its facts. An ended print keeps the headline before every row about contact. `GET /printer/prints` has all filters, and totals that don't depend on them; `GET /printer/prints/{id}` and `/printer/attempts/{id}/timeline` are for one print, `/attempts/{id}/candidates` for which model it may be. Codes and numbers only, never sentences.
- **Diagnostic file** (`printer/diagnostic_file.py`): built from a list of allowed fields, not filtered. It has no names, and no text that the printer sent. A new field goes in only when it can't hold an address, a code, a serial number or a name.
- **Live data.** The browser polls the API's stored observations; it never talks to a printer and never multiplies printer sessions. Camera pictures come from `/api/v1/printer/printers/{id}/camera/frame`, with the server's receipt time in `X-Received-At`; 503 with code `camera_unavailable`, 404 with code `camera_unsupported`.
