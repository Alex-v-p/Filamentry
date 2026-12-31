# Filamentry

## One library with connected printing context

The owner wants a refined personal model library that also knows the filament on hand, the history of printing each part, what will fit the schedule and what the CC2 is doing live. The library is the primary experience. Inventory, planning, printer connection and camera monitoring are in the same scope from the outset. Their records and identifiers should work together. The numbering here organizes the subject matter only.

The owner keeps using desktop OrcaSlicer for slicing and sending files. Printer communication in this app is **read-only**, including for AI. Monitoring and failure alerts are the entire hardware remit. No printer control surfaces or control API are wanted.

## One job that ties it together

“Find the revision of the cable sleeve that actually fit the wall, tell me whether I can print two in black using the spools I have left, and tell me when I need to be back.”

Find the design from imperfect clues. See what was printed last time and on which physical setup. Select the proven revision, check the exact slice or request a new estimate, assign material, schedule the job and monitor it. When something fails, record the partial loss and resume planning without losing the previous work. Next month the successful settings, filament and notes should be attached to the right revision automatically.

A second example is the 12-plate NAS enclosure. It turns a nearly 77-hour print into decisions about tests, available grams, sleep windows, waiting time and the next required intervention. This example should work even if the printer is disconnected.

## 1. Find and reuse a model

Keep adding a model easy. Support local folders, upload and an optional link-only record. A user should be able to save an interesting model before downloading or slicing it. Support STL and 3MF import, preserve original files and allow related CAD sources, images, notes, PDFs or alternative formats to be attached without pretending to parse them all. Keep collections and tags optional. An offline source stays discoverable.

- Support a 3D preview with rotate, zoom, fit, orientation reset, component inspection and version comparison on phone and desktop. Offer a fast thumbnail for browsing and a lightweight fallback for large assemblies. Show useful dimensions only when units and scale are understood. A missing preview or invalid mesh does not erase the record. Distinguish units inferred from settings from explicitly supplied dimensions.
- Search title, filename, tags, aliases, description, source, maker, material, printer, dimensions, licence notes, known fit, last print and outcome. Combine filters, preserve a useful query and allow returning to recent or favourite models. Handle both English and Dutch aliases when available.
- Keep alternative revisions, successful configurations and rejected fits. A known successful fit can outrank a newer, untested revision. Exact duplicate bytes can be shared internally while keeping distinct sources and collection memberships. A geometry similarity suggestion must not automatically merge designs.
- Show a model's print attempts, successful slice, physical dimensions, material and notes. Make “print that one again” locate the right artifact and explain changed prerequisites. A saved model, a plate with usable estimates and a slice prepared for desktop Orca are different states.
- Store source links, attribution, licence notes, creator and version when known. A link and owner-uploaded files can belong to the same model. Desktop and phone users should be able to find a link again, copy it or update it. External site search and automatic downloads are outside the requested scope.

## 2. Make AI useful

Start where the model library saves time. A plain filter and an editable description must still work without AI. A proposed tag needs a way to accept, edit, reject or lock it. Summaries should explain likely use, dimensions, material history and known caveats. Missing values stay missing.

| Owner request | Evidence a good answer must use |
|---|---|
| “Find the split thing I used for a network cable through a 25 mm wall hole.” | Match aliases and past notes. Show the successful sleeve revision and its actual evidence. |
| “Show small parts I can print with less than 50 g of black PETG.” | Filter by validated black PETG requirements, quantities, profile and reserve. List missing estimates separately. |
| “Which version fit, and what did I change?” | Compare revision notes, measurements, print outcomes and material. Do not equate latest with proven. |
| “Why can't I fit this job on my remaining rolls?” | Explain the deterministic planner's per-spool constraints, name the affected plate and quantify the minimum shortfall. |
| “Suggest tags for these new files.” | Use names, available geometry, embedded metadata and preview evidence. Allow review and bulk correction. Keep manually chosen tags. |
| “Is something wrong with this print?” | Present the latest usable camera frame, observation time, potential symptom and related evidence. Distinguish a possible issue, a stream outage and an actual printer-reported error. |

Separate eliciting intent from executing a change. The language model can propose filters, explain results and assist with tagging. The deterministic calculation owns grams, schedules, capability checks and allocation. Never let a generated answer start, stop, heat, move or change a printer. Camera-based print failure detection and alerts are explicitly desired. Let the owner enable the detector, choose sensitivity or a minimum persistence window, inspect a short sequence of evidence and dismiss a false positive. Detect candidates such as loose filament strands, a piece apparently moving off the bed or a lifted corner. A single reflection or momentary obstruction should not generate repeated incidents. Show detection uptime, last usable frame, model status and how old the evidence is. Use a short configurable local buffer and brief incident evidence instead of indefinitely storing camera feeds. A detection alone cannot mark a job failed or change stock.

## 3. Manage physical filament

Create one record per real spool. Minimum inputs are material, colour, remaining amount or gross weight plus tare, and an identifying label. Allow several visually identical partial spools. Link them manually to CANVAS slots and update those links as the load changes. Identification by a simple human label is sufficient. A manually identified spool must work with no tag reader or feeder integration.

Make a quick weigh-in fast enough to do repeatedly. Show measurement age, gross, tare, net, reserved, free, expected leftover and confidence separately. A measured value overrides the running estimate through a visible reconciliation. Prevent negative net weights and double assignment. Avoid requiring a scale after every print.

Keep colour matching distinct from material compatibility. A hidden frame could permit either black or white PETG while visible panels must be uniform. The owner can lock a specific brand, finish, family or spool. A change to a different material needs explicit approval and a compatible desktop slice. A feeder with four channels is not equivalent to four independent printers. A spare spool is not automatically eligible for a mid-print refill.

## 4. Schedule a real week

**Priority order.** Never allocate more than is available or violate the chosen operator windows. Among feasible plans, finish early. Use fewer interventions and smaller unusable leftovers as tie-breakers. The input is a planning list of projects with copies, dependencies, deadlines, required settings, accepted alternatives and optional fit tests. Let the owner express hard constraints separately from preferences.

- “I can remove a print before work and after 18:00.” “I do not want to get up at 03:00.” “I am fine with a completed print waiting until morning.” “This particular job must not run overnight.” These are different conditions.
- Preserve the estimated print time separately from project completion time. Add cleanup, loading, cooling, fit review, queued work and waiting for the owner. Show which estimate includes which allowance.
- Present a feasible sequence with assigned printer, spool or slot per channel, grams reserved, expected remaining amount, start, finish, likely next intervention and any pending approval. Let the owner pin a plate, alter a spool or weigh it again and compare the resulting plan before accepting.
- When there is no feasible plan, name the blocker and the smallest useful changes. Alternatives might include delaying a deadline, buying a larger spool, using an acceptable colour, leaving out an optional tool or splitting a plate back in the slicer. Keep all unapproved alternatives separate.
- On failure, ask what was consumed or use a reliable observation. Release the failed reservation, retain successful work, create a distinct retry, update downstream jobs and highlight the changed return time. A plan must survive a restart and reconcile with a print started outside the app.

## 5. Connected printer front end

Make the CC2 the first class of machine tested on real hardware. For every other family, reuse the job and inventory logic while adapting telemetry and controls. Maintain a capability matrix with supported, unverified, temporarily missing and unsupported functions. An offline printer must not block planning or library use.

**Monitor.** Present current job, file or plate association, state, progress, ETA source, temperatures, fresh versus stale data, last contact and useful intervention messages. Support camera access where verified. Keep estimates from the slicer and from the machine separate. A disconnected feed or frozen frame cannot establish completion.

**Continuity.** The existing third-party camera viewer stopped working. Report telemetry age, frame age, last successful connection, capability availability, decoder errors and reconnection attempts independently. A frozen frame must not look live. Preserve useful state during an outage and distinguish a camera-only problem from a lost printer connection. Retrying observation must never interrupt the job or interfere with Orca.

**Associate.** The machine can start a print independently. Match an external file to a library revision and plate using exact identifiers where available, then plausible filename, time, duration and material evidence. Keep ambiguous attempts unlinked until the owner confirms the match. Accept a print that has no library file yet. Reopening the app or replaying an observation must not generate a second attempt. A later successful print must not overwrite the failed attempt.

**Remember.** On completion, suggest the slice's estimated usage per physical spool, then allow corrections. Save outcome, actual elapsed time, operator notes, final weight evidence, photo if selected and whether the part fit. Deduct precisely once for each physical spool. A failed print needs a partial estimate or manual measurement. Keep attempt outcomes separate from camera judgments.

**Alert.** Include a local event inbox with one incident per distinct problem. Relevant changes include a possible visual failure, known printer failure, camera or telemetry interruption, recovery, projected finish moving outside the operator window, low planned stock and completion. Let the owner mute a category or acknowledge a single incident. Additional notification channels are optional. No action on a notification should operate the machine.

## Examples of a finished experience

| Situation | What a good result looks like |
|---|---|
| A remembered design | Search “the two halves around the cable in the wall” or “muurdoorvoer”. Find the 25 mm sleeve, the successful revision b, earlier poor fit, last material and source. |
| Three similar project uploads | A missing estimate stays unknown. The two-colour sample reports 15 g black plus 5 g white on plate 2. The same referenced bytes do not erase separate collection records. |
| A long NAS enclosure project | Plates 01–11 fit the sample. Optional plate 12 needs 16 g more white under the fixed policy. Two 292 g rolls cannot cover a 314 g reservation on one roll without switching. |
| A live multicolour print | Observe externally initiated A, channel changes, a one-off glare and a persistent issue. One repeated finding yields one reviewable alert. A camera outage leaves telemetry working and vice versa. |
| A failure and a retry | Record two independent, externally started jobs. For the separate plate 06 accounting test, record a 44 g partial loss only once, leaving Black B at 114 g. Replan without disturbing completed plates. |
| Other printers | A limited read-only provider still shows supported measurements. A missing camera or channel is explicitly unsupported. The printer plugin exposes no machine commands. |
| AI unavailable | Filters, file lookup, manual tags, camera viewing where supported, inventory, scheduling and ordinary device alerts continue. Show that visual detection is unavailable. |
