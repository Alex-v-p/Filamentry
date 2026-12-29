# Quick forms coverage

This checklist follows the form inventory in the third quick study. Counts start with the form or action visible, except where the first entry explicitly includes opening a dialog. T is a tap and E is entering one field. Counts are traced through the UI and specs. Browser verification is pending.

| Inventory | Flow | Taps before → now | Executable case or work left |
|---|---|---|---|
| D | Edit model | Unchanged blocked → 1T. Changed 1T+E → 1T+E | `edit-drawer.spec.ts` covers an unchanged edit, a blank name with notes, a refusal, and stale values. |
| D | Edit description | 1T+1E → 1T+1E | `description-suggestions.spec.ts` covers the typed value after a stale basis. The suggestion controls still need their own local feedback. |
| D | Rename revision | 1T+1E → 1T+1E | `revision-dialogs.spec.ts` covers a blank name and a stale note. |
| D | Rename model tag | Unchanged blocked → 1T. Rename 1T+1E → 1T+1E | `tag-dialog.spec.ts` covers the existing save path. An explicit unchanged click test remains. |
| D | Source link | 1T+1E → 1T+1E | `link-rules.spec.ts` covers bad addresses. A dialog-level refusal spec remains. |
| D | Unit, measured size, own size | Unchanged blocked → 1T. Unit 2T → 2T | `unit-dialog.spec.ts` covers a blank measurement, an unchanged edit, an explicit size clear, and stale edits. |
| D | Model fit | Missing result blocked → 1T to see why. Choose and save 2T → 2T | `fit-drawer.spec.ts` covers an unanswered choice, Not checked, success, and a stale result. |
| D | Rename file | Blank blocked → 1T to see why. Rename 1T+1E → 1T+1E | `file-dialogs.spec.ts` and `test_quick_forms.py` cover an invalid extension, full disk, and unchanged rename. `test_imports_file_actions.py` covers watched files, original figures, and Undo. |
| D | Move file to a revision | Missing target blocked → 1T to see why. Move 2T → 2T | `file-dialogs.spec.ts` covers no destination and the selected destination. `test_imports_file_actions.py` covers movement and Undo. |
| D | Add or edit a part | Add 1T+1E → 1T with the proposed name. Edit 1T+E → 1T+E | `part-dialogs.spec.ts` covers the proposed name and quantity, and keeping a duplicate name in the dialog. `model-parts.spec.ts` checks the refreshed versions and quantities after a stale edit. |
| D | Choose part for merge, split, or bring back | Missing target blocked → 1T to see why. Choose and save 2T → 2T | `part-dialogs.spec.ts` covers an empty picker. Refusals after these action-only confirmations still use the existing action recovery. |
| D | Plate contents | 1T+E → 1T+E | `part-dialogs.spec.ts` covers a plate with no named pieces. Saving existing counts can confirm contents for older prints. `model-parts.spec.ts` covers saving existing counts and Undo. Deferring a partially named plate needs a separate representation from confirmed contents. |
| D | Edit all parts | 1T+E → 1T+E | `edit-parts.spec.ts` covers multiple blank rows, a merge, a stale edit, and a confirmed save without a receipt. |
| F | New or renamed collections, tags, aliases, and saved searches | 1T+1E → 1T+1E | `collection-dialogs.spec.ts` covers renaming across a newer version. `other-names-dialog.spec.ts` covers alias entry and duplicates. `filter-bar.spec.ts` covers opening Save this search with zero matches. |
| F | Merge names, tags, or collections | Choose and merge 2T → 2T | `collection-dialogs.spec.ts` covers a missing target and a chosen target. |
| F | Other names | 1T+1E → 1T+1E | `other-names-dialog.spec.ts` covers duplicates, stale choices, lost answers, and Undo. |
| F | Bulk tags | 1T+E → 1T+E | The form uses the shared footer. Existing bulk results keep their per-model recovery. A failed-row spec at the tag form remains. |
| F | Choose collections or make a collection in the picker | Existing 1T plus picks → 1T plus picks | `collection-picker.spec.ts` covers selection after creating a collection, Escape, and lost answers. |
| F | Add models to a collection | Choose and add 2T → 2T | `collection-dialogs.spec.ts` covers missing selection then a valid one-tap submit. |
| F | Name unknown filament | All editable channels + 1T → one supplied channel + 1T | `filament-naming.spec.ts` covers partial entry, a blank action, ownership by the slicer, and a lookup after reload. |
| F | Library filters | Apply 1T → 1T | `filter-bar.spec.ts` covers reopening and focusing an invalid field. `filter-draft.spec.ts` covers grams and inverted bounds. |
| F | Save search or save changes | Zero matches blocked → 2T+1E with a typed name. Existing 2T+1E → 2T+1E | `filter-bar.spec.ts` covers opening the form. Keep the existing save and stale-version specs. |
| F | Selection, archive some, and retry partial changes | Existing counts | Slice 6 owns `library/select` and the bulk API. Keep item-level receipts and retry only refusals. |
| F | Other filter sheets | Existing counts | Activity filters still use their existing optional inputs. Print filters and model history belong to slices 1 and 2. |
| G | Sign in or sign in again | 1T+1E → 1T+1E | `sign-in-page.spec.ts` covers blank and throttled sign-in. `sign-in-again-form.spec.ts` covers preserving the underlying edit. |
| G | First setup or reset | First 2T+3E → 1T+2E. Reset 1T+3E → 1T+3E | `setup-page.spec.ts` covers empty default, explicit sample data, reset, keyboard-only refusal, throttle, secret storage, and a lost answer. |
| G | Change password | 1T+3E → 1T+3E | `password-dialog.spec.ts` covers missing fields, keeping secrets out of storage, and a lost response. |
| G | AI limits | 1T+E → 1T+E, with blank values retaining limits | `ai-settings-page.spec.ts` covers invalid and optional limits. |
| G | AI proposed changes, tag suggestions and edits, bulk AI decisions, run retry/test, and questions | Existing counts | Dedicated migration and tap specs remain for these screens. |
| G | Picture settings, detection review, trials, labels, and trial results | Existing counts | Dedicated migration and tap specs remain. Alert detail, inbox, and mute are owned by slice 7. |
| H | Undo | 2T including preview → 2T | `activity-page.spec.ts` covers stale eligibility, storage recovery, success and a lost response. |
| H | Permanent deletion | 2T including preview → 2T | `archive-page.spec.ts` covers an explicit confirmation, a refused preview and a full-disk refusal. |
| H | Load or remove demo data | Load 1T → 1T. Remove 2T, or 3T with owner changes → same | `demo-section.spec.ts` covers the changed preview, no answer, and loading failures. Load keeps its existing progress and retry UI. |
| H | Pause or resume monitoring | Pause 2T → 2T. Resume 1T → 1T | `printer-page.spec.ts` checks that cancelling sends nothing, reopening works immediately, and confirming sends one one-hour pause. It also covers direct resume and refusal at the action. Slice 1 owns the Printer connection page. |
| H | Confirmations, leave or discard, conflict and unsaved recovery, information and load recovery | Existing counts | Explicit confirmations and draft protections are retained. The generic confirmation and recovery inventory still needs a regression pass. |
| H | Storage check or clear | Check or cache 1T → 1T. Previews 2T → 2T | `storage-page.spec.ts` covers cache, confirmation before clearing previews, and a local refusal with retry. |

Inventory A, B, C, and E are covered by the print, filament, planner, and intake slices. The parts/revision add flow, planner estimates and settings, project actions, alert detail, and inbox also have separate owners. The join runs the per-slice specs and the phone scenes against the merged work.
