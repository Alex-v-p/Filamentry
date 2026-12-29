<!-- delete-before-merge -->
# Quick foundation

All URLs use `/api/v1`. Python paths start at `services/api/src/filamentry`, Angular paths at `apps/web/src/app`.

## F1 · Write and read contracts

Use `core.quick_contracts` on the server and `core/api/quick-contracts.ts` on the web.
Extend `QuickWrite` and `QuickResult` in the owning domain. Keep the existing fields of old routes.
Writes add `basis`, `version` and `override_tokens`. Results carry `event_id`, `undo` and `issues`.
An Undo reference is `{ kind: 'printer', id: undo_id }`, or planner, filament, activity or batch with its own id.
Only offer Undo when its id exists. No common write or Undo route.

```py
from filamentry.core.errors import ConflictError, Issue
from filamentry.core.quick_contracts import QuickResult, ResultPatch, UndoRef, warning_issue

# In the route, take an IdempotencyKey and pass the model itself.
return run_once(session, key=key, scope=f"confirm:{attempt_id}", request=body,
                partial=body.patch, result_type=SavedPrint, operation=save_print)
```

With `partial=True`, omission, clear and zero differ recursively. Inspect `model_fields_set`.
Use the default on unmodified routes. Do all current-state checks **inside** the operation.
After locking and validating the target, recompute the evidence. Never trust a client basis alone.

```py
warning = Issue(code="over", field="lines.2.grams", row_id=str(line_id), kind="warning",
                message="You entered 82 g. We thought 65 g was left.")
asked = warning_issue(warning, request=body, scope=f"confirm:{attempt_id}", current_basis=basis)
if asked:
    raise ConflictError(asked.message, issues=[asked])
```

For errors use `Issue(code="weight", field="gross_g", message="Enter the weight on the scale.")`.
Pass `issues=[...]` to the domain error. Old `errors`, `detail` and other context survive.

Use `makeQuickFixtures()` from `core/api/quick-fixtures` for fresh synthetic examples.
`unknown` and `estimate` are result facts. `queue` and `forecast` distinguish 24 g estimated and 29 g held.
`stored`, `refused`, `review`, `home`, `warning`, `conflict`, `saved` and `undone` cover the other states.

```ts
const save = pending.startQuick(body, (snapshot, key) => apiWrite(snapshot, key), readStored);
const end = await save.send();
if (!end) await pending.lookUp(save);
```

Keep the handle and observe `save.ended` until settled. Check again looks up this key.
Only `save.send()` may replay it. Start a new handle after refusal, closure or changed input, including overrides.
Use existing form drafts for forms. Never persist passwords or setup codes. Mark secret fields and use `keepsNothing`.

## F2 · Submission

Import from `shared/ui/forms`. For `createEditForm`, use the directive's submission.
A non-null record version identifies an edit. Unchanged valid edits close their surface or say “Nothing changed.”
Pass `override_tokens` from the form's save request into writes that support warnings.

```html
<form #edit="appEditForm" [appEditForm]="form">
  <app-text-field appSubmitField="name" label="Name" [formField]="form.fields.name" />
  <app-submit-summary [feedback]="edit.submission" />
  <button appButton kind="primary" type="submit" [saving]="form.saving()">Save</button>
</form>
```

For another controller, create one `SubmitFeedback` in an injection context. Use signal-backed rules.

```ts
readonly feedback = new SubmitFeedback({
  validate: () => this.weight() === '' ? [{ field: 'gross_g', message: 'Enter the weight on the scale.' }] : [],
  revision: this.weight,
  submit: async (tokens) => { await this.saveWeight(tokens); },
  noAnswer: this.form.noAnswer,
  checkAgain: this.form.checkAgain,
  review: () => this.reloadFacts(),
});
```

```html
<section [appSubmitFeedback]="feedback">
  <input appSubmitField="gross_g" [value]="weight()" (input)="weight.set($any($event.target).value)" />
  <app-submit-summary [feedback]="feedback" />
  <button appButton kind="primary" [saving]="feedback.busy()" (click)="feedback.submit()">Save weight</button>
</section>
```

A controller with its own validation can supply `issues: () => ...` and call `feedback.refuse(problem)`.
Use `feedback.present(false)` for a late refusal. Never interpret a lost response as a successful write.
A drawer projects the summary as `surfaceNote`. Wire a separate footer button to `edit.save()` or `feedback.submit()`.
Keep a wrapper rendered for hidden fields, e.g. `<div appSubmitField="spool" submitTarget="button" [submitReveal]="openMore">`.
For rows give `rows: () => ({lines: this.rows().map(r => r.id)})` in request order or bind `[submitRows]` on an edit.
Register `[appSubmitField]="'lines.' + row.id + '.grams'"`. For picker changes call `feedback.corrected(key)`.
See `features/patterns/forms-patterns-live` and `shared/prints/result-form/result-sheet` for both styles.

## F3 · One result form

In `shared/prints/result-form`, import `PrintResultForms` from `print-result-forms`, card and port from `quick-result-port`.
Use only identity and intent. Server facts provide quantities. `open` and `commit` return `ResultFormOutcome` with optional typed Undo.

```ts
const input = { use: 'confirm', printId, basis: facts.basis, version: facts.version! } as const;
await forms.open({ ...input, focus: 'grams' }, origin);
await forms.commit(input, 'good', origin); // or started, failed, unknown
const port = mockQuickResultPort({ kind: 'later' });
TestBed.overrideProvider(QUICK_RESULT_PORT, { useValue: port });
```

`<app-quick-result-card [input]="input" [facts]="facts" (completed)="refresh($event)" />`
The temporary card delegates to the service. Slice 1 supplies the real controller through `QUICK_RESULT_PORT`.
Return `'repair'` to open the existing sheet with the action selected. This is also the default until integration.
The mock records `port.calls`. It never writes. Keep `outsidePlan` and all identifiers through the final request builder.

## Router handoff

Replace the 501 refusals in place. All routers are protected and already in `modules.py`.
1 owns `planner/routes_record.py`, 2 `planner/queue/routes.py`, 3 `planner/routes_forecast.py`.
4 owns `filament/routes_apply.py`, 5 `filament/slot_review/routes.py`, 6 `imports/drops/routes.py`.
The slot URL is `/filament/slot-reviews`. Keep the method and path parameters of each stub.
At integration replace placeholder assertions with domain tests, then regenerate OpenAPI and the client once.
Run the blocker scan with `node --test apps/web/src/app/shared/ui/forms/form/submit-regression.test.mjs`.
