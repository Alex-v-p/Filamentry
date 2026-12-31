# The quick way

> **Where this stands (31 December 2026).** The owner likes that everyday work takes fewer taps, and finds that the changes made for it look bad and messy. The tap counts stay, the look has to be done again. This page says what changed since the approved design, what must not get lost, and where to begin.

## In short

At the printer you can see that a plate failed without knowing how many grams it used. The old flow took three or four taps to record the failure. Getting a retry took at least five and could be blocked. Now **Failed** on the next planned plate records the failure and requests a retry in one tap. The grams can wait.

Other tasks follow the same rule. Library now shows work in progress above the catalogue. You can log an unnamed print, queue a model without a schedule, keep a scale reading without knowing the empty weight and add files before sorting them. The detailed forms are still there.

**Keep the short paths.** Show what a tap will record, let people correct the suggestion and make the result easy to undo. Putting **Failed** in a menu or asking for confirmation on every save would lose the gain.

**Redo the presentation.** Several screens put the new controls above the old ones. Library has competing primary buttons. Planner gives a plate and its queue nearly identical rows of actions. A saved print can get two panels and a toast. On a phone, more facts arriving can move the button someone is reaching for. Start with the everyday states below before changing the detailed forms.

This compares the [approved design](README.md) and build `0c8fa100` with `d0e04a38`. Where the old flow requires more steps, keep the behaviour and limits below. File paths starting with `features/`, `shared/` or `core/` are under `apps/web/src/app/`. Read the inline templates in the TypeScript files too.

## The rules that made it quick

- **Fill in what is known.** Use the model or plate already in view. For a manual log with matching filament, prefer the reservation, then a single matching loaded spool, then a matching spool last used for the model, then the only suitable spool. Leave an ambiguous choice open. Show the spool and mark estimates with ≈. A change in the background must never silently switch the spool shown at **Started**. See `services/api/src/filamentry/printer/form_lines.py` and `features/home/quick-scenes.spec.ts`.
- **Ask for the minimum.** A print can have no name, result or spool. A spool can start with just its assigned code. A weight needs a spool and a scale reading. Keep details available through **More** or **Change**. Show stale status with the last known time. **Started** records a fact. It never operates the printer.
- **Warn when a fact is surprising.** Explain the effect beside **Do it anyway**, for example if use exceeds the stock on record. Ask again if the numbers change. Stop a save that would lose or misstate data, such as replacing entered piece counts with an incompatible result.
- **A button must explain what is missing.** Let people press Save. Explain each problem at its field and beside the action. Open hidden sections and focus the first bad field. Make the summary take people back to it. Give an external block such as being offline a visible reason. See `shared/ui/forms/form/submit-feedback.spec.ts`.
- **Save once and offer Undo.** A reversible action needs a short account of what changed, with correction or Undo close by. Keep a preview for Undo from Activity and confirmation for permanent deletion. Close an unchanged edit without writing. A lost reply means the outcome is unknown. Check the original save before trying again. See `core/saves/pending-saves.ts` and [form coverage](quick-form-coverage.md).
- **Count from the named screen with the item visible.** T is one app tap, including opening, choosing and saving. E is entering one field, including focus. Do not count scrolling, dismissing the keyboard, the phone’s file picker, physical work or waiting. A button below the fold still costs one tap, even if it is hard to find.

### Facts a shorter form must preserve

1. A new manual log with no contrary time counts **after the last weighing**. Deduct known use once without inventing a start or end time. Show the weighing time and a way to change the order. Ask about it if entered times conflict. Keep the whole print total separate from grams used after weighing.
2. A manual log without a spool **holds no stock**. Keep any grams on the print. Filament offers **Choose** later. Printer reports can still hold possible spools from the slots. If a failed print names a spool but leaves use unknown, keep that spool out of new allocations until the uncertainty is resolved. See `features/filament/page/filament-page.ts` and `services/api/tests/test_phone_log.py`.
3. **Unanswered, unknown and zero differ.** An untouched answer on an edit keeps the saved value. A blank new amount or a deliberate clear means unknown. A typed 0 means zero. Switching answers must preserve typed grams, earlier totals and any split. Keep drafts through hidden fields, refusals and lost replies. Never store passwords or setup codes for recovery. See `shared/prints/result-form/result-form-weighings.spec.ts` and `features/sign-in/setup-page.spec.ts`.
4. Keep stock held for a print separate from stock used. In scene 2, starting with 100 g and 29 g held leaves 71 g free. **Done** counts four pieces and ≈24 g once, leaving 76 g free. **Failed** must never assume the full success estimate. A planned failure requests one retry. An independent failure earns no project credit and requests none. Weighing alone never confirms a print. See `services/api/tests/test_quick_scenes.py`.

## Tap budget

The approved column uses the original flow tables and the before counts recorded for the quick work. “Blocked” means the record could not be saved that way. “Not counted” means there is no comparable total. Do not add separate old counts for a combined scene.

The limit is a maximum for the stated case with the suggested values. Rows overlap. The numbered scenes are spread across the tests below. Counts come from the controls and test steps. Some tests simulate opening a form. A test of a label alone does not guard the tap count.

| Moment and starting point | Approved | Now | Limit | Test under `apps/web/src/app/` |
|---|---|---|---|---|
| First setup, samples offered, start empty | 2T+3E | 1T+2E | 1T+2E | `features/sign-in/setup-page.spec.ts` |
| Library → see next plate | 1+T | 0T | 0T | `features/home/library-start.spec.ts` |
| Library → open log / weighing | 2–3T / 2T | 1T each | 1T each | `features/home/library-start.spec.ts` |
| Log a print visible → good / failure | 2T+1E / 3T+1E | 2T each | 2T each | `shared/prints/result-form/log-feedback.spec.ts` (opens form in test) |
| 1 · Library, stale printer → unnamed log, result open | blocked | 2T | 2T | `features/home/quick-scenes.spec.ts` |
| Next → Started, Library / Planner | 4T / 3T | 1T | 1T | `features/home/quick-scenes.spec.ts`, `features/planner/page/planner-page.spec.ts` |
| Printer → Started, Done or Failed on Next | not counted | 1T | 1T each | `features/printer/live/next-in-plan.spec.ts` (labels only) |
| 2 · Library → Started, later Done on same copy | not counted | 2T | 2T total | `features/home/quick-scenes.spec.ts` |
| Planner → Done, missed start / already started manually | 3T / 3+T from detail | 1T | 1T | `features/planner/page/planner-page.spec.ts` |
| Visible printer report → confirm result | 2–4T | 1T | 1T | `shared/prints/result-form/log-feedback.spec.ts` |
| Saved grams → edit and save | 3T+1E | 2T+1E | 2T+1E | `shared/prints/result-form/log-feedback.spec.ts`, scene 3 |
| 3 · Printer → confirm, correct 24 to 18 g, Undo, including lost reply | not counted | 4T+1E | 4T+1E | `features/printer/live/printer-page.spec.ts` |
| 4 · Next → Failed with unknown use and retry | 3–4T for failure, 5+T or blocked for retry | 1T | 1T total | `features/home/quick-scenes.spec.ts` and API scene 4 |
| Model → log good / start independently | 3T / 4T | 2T each | 2T each | `features/models/page/model-changes.spec.ts` and `shared/prints/result-form/log-feedback.spec.ts` (separate steps) |
| 5 · Queued model → start independent copy, later Failed | not counted | 3T | 3T total | `features/models/page/model-changes.spec.ts` |
| Model → Print next | 5–6T | 1T | 1T | `features/models/page/model-frame.spec.ts` |
| Single-part model → Add to queue | not counted | 1T | 1T | `features/models/page/model-frame.spec.ts` (label only, path traced in `queue-actions.html`) |
| Multipart model → Plan this project → Add 12 plates | not counted | 2T | 2T | `features/models/page/model-changes.spec.ts` |
| 6 · Empty Planner → Choose models → Add 12 plates | 4–5T plus questions | 2T | 2T | `features/planner/add-models/add-models-page.spec.ts` |
| Plate row → add a copy | 7T | 1T | 1T | `features/planner/edit/edit-page.spec.ts` |
| Queue edit → add or remove one set | not counted | 1T | 1T | `features/planner/edit/edit-page.spec.ts` |
| Queue edit → Next, Skip for now or Resume | not counted | 1T | 1T each | `features/planner/edit/edit-page.spec.ts` |
| Queue → Fits or Doesn’t fit for one part | 3T | 1T | 1T | `features/planner/page/planner-page.spec.ts` |
| Full fit page → one Fits answer and Save | 2T | 2T | 2T | `features/planner/fit/fit-page.spec.ts` |
| Choose spool visible → matching spool | 5+T | 2T | 2T | `features/planner/menus/plate-menus.spec.ts` |
| Proposal ready → accept schedule | 1T extra | 1T | 1T | `features/planner/proposal/proposal-page.spec.ts` |
| Remove schedule visible → remove, keep queue | not counted | 2T | 2T | `features/planner/planner-way.spec.ts` |
| Weigh suggested spool, idle / during print | 2T+1E / 3+T+1E | 2T+1E | 2T+1E | `features/filament/page/filament-join.spec.ts`, `features/filament/weigh/weigh-panel-answers.spec.ts` |
| Library → weigh suggested spool | 3T+1E | 2T+1E | 2T+1E | `features/home/library-start.spec.ts` + weighing tests above (separate steps) |
| 7 · Filament → Weigh, save blank, enter 600 g, save | not counted | 3T+1E | 3T+1E | `features/filament/page/filament-join.spec.ts` |
| Filament → register a spool, leaving optional details for later | 4T+2E or 5T | 2T | 2T | `features/filament/add/add-spool-drawer.spec.ts` (details now optional) |
| 8 · Filament → add unidentified spool | blocked | 2T | 2T | `features/filament/page/filament-join.spec.ts` |
| Filament → add Black PLA, amount unknown | not counted | 3T | 3T | `features/filament/add/add-spool-drawer.spec.ts` |
| Slot → place spool / move occupied spool | 4T / 5+T | 2T | 2T | `features/filament/slots/quick-slot-flows.spec.ts` |
| Slot → unknown time and contents | 5T | 3T | 3T | `features/filament/slots/quick-slot-flows.spec.ts` |
| Slot → Earlier today → place spool | 6T+1E | 3T+1E | 3T+1E | `features/filament/slots/quick-slot-flows.spec.ts` |
| 9 · Same change, then Review and move one print | not counted | 5T+1E | 5T+1E total | `features/filament/slots/quick-slot-flows.spec.ts` |
| Add one file / multipart / 50 files | 3T / 5T / 6T | 1T | 1T | `shared/adding/add-files-button.spec.ts` (1, 101 and 300 files, same picker) |
| 10 · Add files → enqueue 300 including two refusals | not counted (several batches) | 1T | 1T | `shared/adding/add-files-button.spec.ts` |
| Save a link → paste and save | 2–3T+1E | 2T+1E | 2T+1E | `features/add/link/link-page.spec.ts` (after opening) |
| Watch a folder → entire folder → save | 4+T | 3T | 3T | `features/folders/pick/folder-picker-page.spec.ts` (after opening) |
| Parts → add proposed part | not counted | 2T | 2T | `features/models/parts/model-parts.spec.ts` |
| Model edit → close unchanged with Save | not counted | 1T | 1T | `features/models/edit/edit-drawer.spec.ts` |
| Empty AI proposal selection → show why | blocked | 1T | 1T | `features/ai/changes/change-form.spec.ts` |
| Invalid form → explanation and focus | not counted | 1T | 1T | `shared/ui/forms/form/submit-feedback.spec.ts` |
| Activity → preview and undo an eligible rename | 2T | 2T | 2T | `features/activity/activity-page.spec.ts` |
| Activity → preview and undo current print step | not counted | 2T | 2T | `features/activity/activity-page.spec.ts` |

For saved effects, pair the web tests with `services/api/tests/test_quick_scenes.py` (2–8), `test_phone_log.py` (manual logs), `test_quick_slots.py` (9) and `test_quick_files.py` (bulk intake). Only scenes 1, 2 and 4 are in `quick-scenes.spec.ts`.

## Screen by screen

### Start block on Library

<img src="quick-way/library-next-and-receipt.webp" width="300" alt="Library on a phone after Done: a receipt, a saved panel, the next plate, a grid of buttons and a toast">
<img src="quick-way/library-while-printing.webp" width="300" alt="Library on a phone while a print runs: outcome lines, four actions, the next plate and the same grid">

**Designed.** [D1, Layout by width and First use](D1.md) (A4, G3, G74) puts search and the catalogue first on a phone. An empty library offers ways to add models. The old `library-page.html` put the phone printer bar after filters. [D7, Inbox order](D7.md) keeps alert review in the inbox.

**Now.** On unfiltered All models, even when empty, `library-page.html` puts the start block and import progress before phone search or first use. Searches, filters and question results skip the block. The tab is still **Library**.

In `library-start.html`, the order when present is alert, saved result, manual prints, printer status, start notice, then Next or waiting count. Next has a **Change** link, plate and estimates, three equal buttons **Started**, **Done**, **Failed**, then what Done and Failed mean. With a manual print active, Next offers **View queue** instead.

Below that, a two-column grid becomes four columns at 1100 px. **Log a print** and **Add files** are both primary. **Weigh** (or **Add a spool**) and **Save a link** are normal. Quiet **Watch a folder** and **More** follow, then transfers.

**Why.** Zero taps to see Next, one to record a start or open a task. A slow printer response need not delay the shortcuts.

**What looks wrong or messy.** The alert, result and status can push the whole grid and search down as they arrive. The two primary buttons compete with each other and, on desktop, with **Add model**. The saved panel repeats the print name and verdict already in `result-receipt.ts`. After one tap on **Done**, the same result shows three times: the receipt, the saved panel and the toast, with **Undo** in two of them. While a print runs, two lines say what Done and Failed would record before anything has happened.

**Direction.** Give current work one stable place and keep the shortcuts easy to locate as status changes. Keep the effect of Done and Failed with their buttons.

**Files.** `features/library/page/library-page.html`, `features/library/page/library-page.ts`, `features/home/library-start.html`, `features/home/library-start.ts`, `shared/adding/add-files-button.ts`, `shared/prints/result-form/result-receipt.ts`.

### Log a print and the result form

<img src="quick-way/log-a-print-after-weighing.webp" width="300" alt="Log a print: four outcome buttons of different widths above the form, and two controls named Change">

**Designed.** [D6, Result form](D6.md) (J6, J27) asks what was printed, then result, pieces, fit, revision and times, weighing, filament, note and photo. The effect comes before **Save print**. A name, model or plate was required. [D2, M1 More](flows/D2.md) put manual logging in the model menu.

**Now.** With Good selected by default, `result-sheet.html` starts a normal log with “Blank means unknown”, then normal **Save failure** and **Save with result open** buttons. These save immediately. **Started** sits beside them on a model. Elsewhere it sits in **Other** with **Partly good** and **Cancelled**.

`result-fields.html` follows with optional model or name and filament lines. **More** holds the result selector, pieces, fit, times, another spool, weighing, note and photo as applicable. Effects and problems precede the primary **Save as good** and **Cancel**. The selected result determines the main save label. An edit uses **Save change**. An inline printer report offers **Confirm good**, **Confirm failed** or **Save with result open**. On the Printer receipt the amount itself is a button, such as **≈24 g · Change**, beside **Undo**.

**Why.** Log and save in two taps, including an unnamed failure. A visible report takes one tap. Tapping the saved grams opens the correction at that field.

**What looks wrong or messy.** On a phone the four outcome buttons wrap to different heights and leave **Other** alone on a second row. The alternatives save above the facts, while the default saves below them. **Other** saves a result on selection. **More** shows the same choices as a segmented control and chips that only change the form. In `filament-line.ts` the weighing sentence ends with a **Change** link directly above a quiet **Change** button for the spool. Opening the timing question replaces one line with a fieldset and moves the grams down.

**Direction.** Keep the three common outcomes visible together with the proposed use. Name the two changes by what they change and keep the amount in place while answering.

**Files.** Under `shared/prints/result-form/`, see `result-sheet.html`, `result-sheet.ts`, `result-fields.html`, `filament-line.ts`, `form-state.ts`, `result-question.ts` and `printed-field.ts`. Also `features/printer/live/printer-page.html` and `features/models/page/model-header.html`.

### Queue and Planner page

<img src="quick-way/planner-queue-with-schedule.webp" width="300" alt="Planner: ten buttons in one card, above the accepted plan">

**Designed.** [D5, Projects and adding models](D5.md) (K31, K1) collects choices before adding. See also “While the plan runs” (A17, K27). The accepted plan leads with what happens next. Marking a start or a printed plate opens another form. [D2, Print again](D2.md) makes the detailed print path prominent.

**Now.** A model offers primary **Print next**, normal **Add to queue** or **Plan this project**, and **Log a print**. The detailed print path is under **More**. In the model picker an unticked row has its own Add action. Ticking it removes that action and puts the selection under the sticky batch controls.

`planner-page.html` inserts the queue after calculation notices and before the accepted plan or project list. `queue-panel.html` shows a receipt, counts, current plate, spool, estimated use, time, any hold and what Done records. The main row can show **Started**, primary **Done**, **Failed**, **Change print**, **Choose spool** and **Enter estimate**. Other active cards, queue edits, fit questions, **More plates** and **Remove schedule** follow when applicable.

**Why.** Save one set before sorting out time, stock or fit. Scene 6 preserves all twelve copies in two taps. Eight are ready, two need slices, one waits for fit and one for filament. Accepting a schedule is separate.

**What looks wrong or messy.** A wrapping row of up to six actions can sit above another row of **Next**, **+1 set**, **−1 set**, **Skip for now**, **Undo** and **Change queue** in `queue-actions.html`. The other active cards use normal **Done** buttons. The plate editor also has **− copy**, **Copies** and **+ copy** for a single plate, a different change from adding a set. Below it all, `accepted-plan.html` starts again with its own heading, controls, visits and plates.

**Direction.** Separate actions on this print from changes to the whole set. Make the accepted schedule read as detail for the same work, with the held grams distinct from expected use.

**Files.** `features/models/page/model-header.html` and, under `features/planner/`, `page/planner-page.html`, `page/queue-panel.html`, `page/accepted-plan.html`, `add-models/queue-actions.html`, `add-models/add-models-page.html`, `edit/plate-row.html`.

### Plate fit page

**Designed.** [D5, While the plan runs](D5.md) and [K6–K9](flows/D5.md) require a reason for a failed fit. Saving the answer and accepting a changed plan are separate choices.

**Now.** In the queue, normal **Fits** and **Doesn’t fit** buttons save immediately. **More** opens the page. There, each part has three selectable chips including **Not sure yet**. Per plate, **More** holds an optional reason and date for a misfit, and a note. A possible schedule change appears before the summary and actions.

**Why.** One tap from the queue. On the full page a single verdict and Save suffice, even while a proposed move is being calculated.

**What looks wrong or messy.** In `fit-page.html`, “Fit answers save now” appears above a still-required Save. After **Doesn’t fit**, the timeline and list can move the buttons. **Save the answer only** changes from primary to normal when primary **Accept new plan** appears. A stale preview can put primary **Calculate again** next to a primary save.

**Direction.** Make it clear which answers are already saved. Keep saving the answer in one place while the optional schedule preview changes.

**Files.** `features/planner/page/queue-panel.html`, `features/planner/fit/fit-page.html`, `features/planner/fit/fit-page.ts`.

### Weigh

**Designed.** [D4, Weigh and Weighings and prints together](D4.md) (A14, A16, H17, H33) suggests a spool. On a phone Save follows the reading unless a question replaces the result and buttons. A running print required a timing answer. [H5.5 and H6](flows/D4.md) also show how weighing could lead to confirming use.

**Now.** The picker, any carried reading or print context, large scale field and empty weight come first. On a standalone phone weighing, warnings and optional **More · Timing** precede the summary and wrapping action row. Primary **Save weight** normally has **Save & weigh next** beside it. `weigh-panel.html:135` moves **Filament left** and its stock details below the buttons on that path. On desktop or inside a print they come before the actions.

A reading that identifies a print’s use can lead to a separate offer with primary **Use …**, **Later** and **Undo weight**.

**Why.** Two taps and one entry even during a print. A reading with missing empty weight, a reading below it or uncertain timing can be kept without changing stock. Applying measured use leaves the result alone.

**What looks wrong or messy.** The phone puts the net amount after Save, away from the scale field. The preview can insert warnings above Save and swap the next action for two corrections. “Timing uncertain” outside **More · Timing** and the explanation under the uncertain answer in `weigh-choices.ts` repeat why the reading will not count. The entire form can then turn into a second decision.

**Direction.** Keep scale, empty weight, resulting amount and Save together. Make the saved state unmistakable before offering to use the measurement.

**Files.** Under `features/filament/weigh/`, see `weigh-panel.html`, `weigh-buttons.ts`, `weigh-choices.ts`, `weigh-preview.ts` and `weigh-view.ts`.

### Add a spool

**Designed.** [D4, Add a spool](D4.md) (H4, H26, H16) requires name, material and colour. Weighing starts selected. Capacity starts at 1,000 g.

**Now.** `add-spool-drawer.ts` starts with a code and name hint and a normal **Black PLA** toggle. **Full**, **Weigh**, **About** and **Unknown** follow in a wrapping row, with Unknown selected. The chosen fields and amount appear below. **More** holds name, material, colour and purchase fields. Primary **Add spool** and normal **Cancel** finish the drawer.

**Why.** Open and save in two taps. The server assigns the code. No assumed kilogram or automatic material match. Full needs an actual capacity.

**What looks wrong or messy.** In `how-much-fields.ts`, all four choices use growing normal buttons. Like **Black PLA**, they set `aria-pressed`, but the shared pressed styling targets chips and segmented controls. The material preset stands alone above an unrelated question while its actual fields are hidden.

**Direction.** Show the selected amount mode clearly and connect the preset to the material it changes. Leave the blank path ready to save.

**Files.** `features/filament/add/add-spool-drawer.ts`, `features/filament/add/how-much-fields.ts`, `features/filament/add/add-values.ts`, `apps/web/src/styles/components.css`.

### Slots and late changes

**Designed.** [D4, Slots](D4.md) (A12, A15, H17) uses a picker, a move choice for an occupied spool, a time choice and **Save change**. A late change can affect prints already counted.

**Now.** After the current contents, `slot-drawer.html` has **Earlier**, **Time unknown**, then **Empty**, **Unknown spool**, search, full-width spool buttons, **Add a spool** and **More**. Earlier inserts day and time. Picking contents saves. An occupied row says which slot the move empties. More switches to a picker, radio choices and a separate save.

A late change can leave a receipt with primary **Review**, **Close** and **Undo**. Review shows each print, time, channel, amount and possible destination. A move can wait. A print that may span two spools needs its grams checked.

**Why.** Two taps to place or move. Three and a time entry to record a late change. Reviewing and moving one whole print adds two taps. Moving 24 g changes the two balances from 76/100 to 100/76. Undo restores both.

**What looks wrong or messy.** Time choices and immediate saves use the same normal button style. Long move sentences wrap inside buttons. In `slot-reviews.ts`, each eligible card gets a primary move plus **Keep**, **Later**, **Open print** and sometimes **More**. An eligible group adds another primary **Move all**.

**Direction.** Distinguish setting a time from committing the move. Keep the affected slot and both spool names visible where the decision is made.

**Files.** Under `features/filament/slots/`, see `slot-card.html`, `slot-drawer.html`, `slot-drawer.ts` and `slot-reviews.ts`.

### Add files and uploads

**Designed.** The [D3 flow for adding files](flows/D3.md) (B1, B21, B23, B25) uses **Choose files**, progress, then review. [D3, Behaviour: adding files](D3.md) limits each drop to 100 files with an action to continue.

**Now.** Primary **Add files** opens the picker directly. Transfers continue across app pages while the tab stays open. On Add, the drop area, file types and links precede transfers. **More → Review before adding** and recent imports follow. Detailed mode still uses **Choose files**.

`upload-transfers.html` shows counts, instructions, up to three refusal reasons on a collapsed new batch, then normal **Show files**, retry or recovery, **Undo** and **Review later** as applicable. Show files lists 50 at a time. A stopped transfer can be retried. A refused file needs replacing.

**Why.** One tap to enqueue even 300 files. Scene 10 accounts for 298 saved, one empty and one oversized. No required review or manual batch advance.

**What looks wrong or messy.** The page title and button both say **Add files**. Transfer history, file lists, review and recent imports compete with the same batch count. In `upload-transfers.html` the instruction to replace refused files can sit above **Retry stopped transfers**. The two failures need different actions.

**Direction.** Lead with one batch total and put each repair beside the files it fixes. Keep progress visible when returning from another page.

**Files.** `features/add/page/add-page.html`, `shared/adding/add-files-button.ts`, `shared/adding/upload-transfers.html`, `shared/adding/upload-transfers.ts`, `core/uploads/quick-uploads.ts`.

### Parts dialogs

**Designed.** [D10, Behaviour](D10.md) and [Q24.3, Q24.28, Q20.5, Q22.7](flows/D10.md) separate adding a part, editing the table and saying how many pieces a plate holds. Older prints can need a separate count.

**Now.** **Add a part** proposes an unused “Part N”, including removed names in the check. Name, Purpose and Needed (one) precede primary **Add part** and **Cancel**. An empty merge picker now explains itself on press. The plate dialog puts instructions, exceptions and an optional **Ignore unrecognised pieces on this plate** checkbox above the count steppers, then a summary and primary **Save**.

**Why.** Accepting the suggestion removes a name entry. A duplicate stays editable. After a conflict the user can check the refreshed plate and save their typed counts again.

**What looks wrong or messy.** In `part-dialogs.ts`, the zero rule, removed-part exception, unrecognised-piece explanation, Ignore checkbox and any removed edits can all come before the first number. “Include it in the counts” and “Ignore” sit together with little indication of what leaving the box clear preserves.

**Direction.** Put exceptions with the counts they affect. Saving two unchanged named pieces must keep an unrecognised third piece and leave older prints alone.

**Files.** `features/models/parts/model-parts.ts`, `features/models/parts/part-dialogs.ts`, `features/models/parts/edit-parts.ts`. The open question in [form coverage](quick-form-coverage.md) about the third piece has a regression test in `services/api/tests/test_catalogue_parts.py`.

### Form footers and messages

**Designed.** [D0, Shared components and Forms](D0.md) (P3, P7, P8) already allows Save with mistakes. Long forms put a summary at the top. Drawers put the wide main action first, desktop dialogs put it last. [D8, Proposed changes](D8.md) specifically turned the action off at zero selected models.

**Now.** `submit-summary.ts` shows up to three errors, a link for more, then warnings or recovery actions. Field links reveal and focus controls. An empty AI selection leads to the first checkbox. A blank weighing puts “Enter the weight on the scale.” at the field and the action, with no write.

**Why.** One press explains a block. Enter and the save shortcut use the same checks. A failed save should never require retyping.

**What looks wrong or messy.** In `change-form.html`, the old save problem and new summary are adjacent. In `planning-form.html`, a lost reply can produce two messages and two **Check again** actions, one in the summary and one in the sticky bar. In `part-dialogs.ts`, a lost reply can show **Check again** in the summary while the primary action still says **Add part**. In `add-spool-drawer.ts`, **Check again** replaces the save button. In the model picker the summary scrolls away from the sticky action.

**Direction.** Give each failure one explanation by the action and keep field help. Use one recovery action with the same wording and position across forms.

**Files.** `shared/ui/forms/form/submit-summary.ts`, `shared/ui/forms/form/submit-field-directive.ts`, `features/ai/changes/change-form.html`, `features/settings/planning/planning-form.html`, `features/models/parts/part-dialogs.ts`, `features/filament/add/add-spool-drawer.ts`, `features/planner/add-models/add-models-page.html`.

### Activity

**Designed.** In [D9, Activity](D9.md) under “Groups” and “Undo” (F7, F12), one request groups its steps together. A group has no Undo. Confirmed prints are corrected on the print. Eligible history actions have an effect preview.

**Now.** Below the filters and new-entry control, a quiet **Show sign-ins** appears when the unfiltered feed contains sign-in-only groups. Those groups are hidden initially. Filtering shows matching groups. A row containing a current print Undo reference can show small quiet **Show steps** and small normal **Undo** together. Undo opens a preview with a primary confirmation.

**Why.** Undo is available after the toast disappears, without opening the steps or finding the print. The second tap confirms the preview.

**What looks wrong or messy.** In `activity-row.ts`, **Undo** sits on a group but acts on one print step. In `activity-page.ts`, the footer counts the full feed while days with only hidden sign-ins can disappear. A page of sign-ins can show a total and no rows.

**Direction.** Name the step in the row action and explain hidden entries beside the count. Keep the preview of the actual stock change.

**Files.** `features/activity/activity-page.ts`, `features/activity/list/activity-row.ts`, `features/activity/undo/undo-dialog.ts`, `features/activity/undo/activity-undo.ts`.

## Patterns that were added or bent

| D0 starting point | What to keep and what to merge |
|---|---|
| P1 buttons, P12 amounts | `shared/prints/result-form/quick-result-port.ts` supplies **Done** and **Failed**. Its sibling `quick-print-actions.ts` also handles **Confirm good** and **Confirm failed**. Library Next and Planner implement their own rows. Share the facts and action layout across these four cases. Keep different labels for recording and confirming, and keep the exact copy, spool and estimate seen before tapping. |
| One primary per screen or open surface | `shared/ui/button/button.ts` defaults to normal. Raw `.btn.pri` and `kind="primary"` both count. Check the composed screen, especially Library, stale fit previews and batch moves. Use D0 choices for selection and buttons for actions. A lower emphasis must still allow one tap. |
| P3 surface footer, P7 form actions | `shared/ui/surface/surface-frame.ts` can scroll the body separately. `shared/prints/result-form/result-sheet.ts` opts in only for a model log on a phone page. The picker sticks its row to the bottom. `features/settings/planning/planning-form.html` sticks summary and bar above the tabs. Consolidate the rules for the keyboard, safe area and summary placement. Keep D2’s fixed model actions. |
| P7 mistakes and P8 messages | `shared/ui/forms/form/edit-form-directive.ts` connects the existing edit form to `submit-feedback.ts`. Merge the overlapping mistake list and save problem in `form-messages.ts` with `submit-summary.ts`. Keep focus, a single announcement per attempt and a link for each field. |
| P8 toast with Undo | `shared/prints/result-form/saved-messages.ts` sets a receipt and sends a toast. `result-receipt.ts` still renders a heading and effects in supplement mode. Library and Printer add their own panels. Use one receipt with optional per-line corrections, retry information and Undo. Keep the toast for places where the receipt is out of view. |
| P2 choices, P3 questions, P19 leaving | `features/filament/slots/slot-drawer.html` has two time controls for the same answer. The print form uses both **Other** and **More**. Reuse the same choice and disclosure controls for each purpose. Keep explicit discard when switching to Started would lose grams, a photo, an end time or piece details. |

### Sizes and colours in the diff

Line numbers refer to `d0e04a38`. [D0, Tokens](D0.md) sets a 4 px spacing scale. A local layout limit is listed here for review even when it matches the scale.

- `apps/web/src/styles/components.css:213–222` changes the shared button from fixed height and no wrapping to auto height, 44 px minimum, 100% maximum width, 6 px by 18 px padding and wrapping anywhere. The 44 px target matches D0. The padding sits off the spacing scale. A long label can now change the height of a whole row.
- `features/home/library-start.html:235` writes 1100 px directly. It matches `lg` in `apps/web/src/styles/tokens.css:120`. `features/models/page/model-header.html:38` uses 640 px and 55% for the action column. D2 has a 640 px layout exception.
- `features/filament/slots/slot-drawer.html:192` reduces the grid minimum from 150 to 140 px. `shared/ui/forms/form/submit-summary.ts:21` caps the scrollable list at 28% of the dynamic viewport height.
- Some sizes in changed lines were already there. `features/planner/fit/fit-page.html:96,105` keeps 420 and 520 px field limits. `features/folders/pick/folder-picker-page.html:42` keeps 24 px per level. `features/filament/add/filament-left.ts:21` keeps the 56 px spool drawing.
- No new hard-coded UI colour was found in the web diff. `#111111` in `core/api/quick-fixtures.ts:84` and `features/home/library-start.spec.ts:279` describes test filament. D0 treats filament colour as data.

## Order of work

Each step is one pull request. Check the affected budget rows at 375 × 667 and 375 × 812, with the keyboard open for entries. Check long names at 320 px and both themes.

1. **Library start block.** Done when there is one primary action, search stays easy to find and an arriving alert or printer reply does not move a shortcut under a finger. Replay scenes 1, 2 and 4.
2. **Print outcomes and receipt.** Done when the default and alternative saves are easy to compare, both Change targets name their subject and one saved result has one visible account of the effect. Replay scenes 3 and 5, including a lost reply.
3. **Planner queue and fit.** Done when print, set and schedule actions are distinguishable, the fit save stays in place during calculation and scene 6 shows twelve copies once each.
4. **Shared feedback and footers.** Done when a blank field, a hidden picker, a warning and a lost reply each have one clear next action beside Save. Check focus, Enter, double taps and screen reader announcements. Replay scene 7.
5. **Weigh and add a spool.** Done when the selected amount mode is visible, the scale result stays near Save and an uncounted reading says why. Replay scenes 7 and 8.
6. **Slot picker and review.** Done when time choices look different from immediate saves and a move names the affected spools. Replay scene 9, including Later, reload and Undo.
7. **Upload receipt.** Done when scene 10 shows 298 saved and two reasons after navigation, with a separate retry for stopped transfers and no review required.
8. **Parts and Activity wording.** Done when plate exceptions explain what stays unknown, hidden sign-ins explain the count and a grouped Undo identifies the affected step before the preview.

## Not known

No designer reviewed the changed screens. This is a reading of templates, styles and tests. The four pictures show the build at 375 px with made-up data. Weighing during a print, the review of a late slot change and an upload with refusals still need a picture. Exact wrapping, movement during slow loads, reach with a real keyboard, screen reader speech and elapsed time on a phone still need observation.

The tests cover selected examples. They do not tell us how often suggestions are right, which action people look for first or whether they understand what a saved reading or retry changed. [Form coverage](quick-form-coverage.md) also lists gaps outside the ten scenes. Verify those paths individually before applying one footer everywhere.

## Found while taking the pictures

These are faults in the app, not in its look:

- **A photo as cover doesn't show.** After choosing a PNG as a model's picture, its Library tile says “No preview for this type”. Nothing makes a thumbnail of an image (`_preview_state` in `services/api/src/filamentry/library/summaries.py`).
- **A third STL lands beside the parts.** When STL files are uploaded one by one to the revisions of a model's parts, the third asks which part it is. After the answer the file belongs to the whole model instead of to that part (`services/api/src/filamentry/imports/linking.py`). Seen through the API, not yet tried from the pages.
