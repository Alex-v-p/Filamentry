/** What comes in between while the form is open: weighings, questions, another device, no answer. */
import { TestBed } from '@angular/core/testing';
import { By } from '@angular/platform-browser';

import { WeighPanel } from '../../../features/filament/weigh/weigh-panel';
import { FakeSurfaces } from '../../ui/forms/fake-surfaces';
import { ToastQueue } from '../../ui/toast/toast-queue';
import type { FormLine, ResultFormFacts } from './api-types';
import {
  PRINT,
  answerFacts,
  answerPreviews,
  attempt,
  button,
  confirm,
  element,
  facts,
  fixture,
  formChanged,
  gramsField,
  http,
  lookUps,
  open,
  outcomes,
  press,
  previews,
  refusal,
  saves,
  setUpResultForm,
  settle,
  type,
  typeIn,
} from './result-form-testing';
import { ResultSheet } from './result-sheet';

setUpResultForm();

const [line] = facts().lines;

const AT_18_12 = '2026-01-15T17:12:00Z';

function weighed(changes: Partial<NonNullable<FormLine['question']>> = {}): ResultFormFacts {
  const question = {
    weighed_at: AT_18_12,
    effective_weighed_at: changes.weighed_at ?? AT_18_12,
    net_g: '171',
    seen_running: false,
    first_part_g: '12',
    ...changes,
  };

  return facts({
    basis: 'weighed',
    end: { ended_by: '2026-01-15T18:30:00Z', earliest_at: null, is_seen: false },
    lines: [{ ...line, question }],
  });
}

/** Presses the main button; the server says that something came in between. */
async function saveIntoChange(now: ResultFormFacts): Promise<void> {
  await press('Primary action');
  await answerPreviews();

  const [save] = saves();

  save.flush(formChanged, refusal);
  await settle();
  await answerFacts(now);
}

it('never books grams of the whole print as what came after a new weighing', async () => {
  await open(confirm);
  await type('18');
  await saveIntoChange(weighed({ seen_running: true }));

  expect(gramsField().value).toBe('');
  expect(element.textContent).toContain('18 g');

  await press('Primary action');
  expect(saves()).toEqual([]);
});

/** The radios of the question about a weighing, in their order on screen. */
async function answerWeighing(place: number): Promise<void> {
  element.querySelectorAll<HTMLInputElement>('app-filament-line input[type=radio]')[place].click();
  await settle();
}

it('keeps the typed number until the answer asks for it again', async () => {
  await open(confirm);
  await type('18');
  await saveIntoChange(weighed());

  expect(gramsField().value).toBe('');
  expect(element.textContent).toContain('You entered 18 g for the whole print.');

  await press('Clear earlier amount');
  await press('Restore');
  expect(element.textContent).toContain('You entered 18 g for the whole print.');

  await answerWeighing(1);
  expect(gramsField().value).toBe('');

  await answerWeighing(0);
  expect(gramsField().value).toBe('18');
});

it('asks again when a later weighing takes the place of the answered one', async () => {
  await open(confirm, weighed());
  element.querySelectorAll<HTMLInputElement>('app-filament-line input[type=radio]')[1].click();
  await settle();
  await type('6');
  await saveIntoChange(weighed({ weighed_at: '2026-01-15T17:40:00Z' }));
  await press('Primary action');

  expect(element.textContent).toContain('clear the earlier amount');
  expect(saves()).toEqual([]);
});

it('never books what came after a weighing as the whole print once that is undone', async () => {
  await open(confirm, weighed());
  element.querySelectorAll<HTMLInputElement>('app-filament-line input[type=radio]')[1].click();
  await settle();
  await type('6');
  await saveIntoChange(facts({ basis: 'undone' }));
  await press('Primary action');

  expect(gramsField().value).toBe('');
  expect(saves()).toEqual([]);
});

it('keeps what was typed when something else changed, and saves it on the new facts', async () => {
  await open(confirm);
  await type('9');
  await saveIntoChange(facts({ basis: 'newer' }));

  expect(gramsField().value).toBe('9');

  await press('Primary action');
  await answerPreviews();

  const [save] = saves();

  expect(save.request.body).toMatchObject({ basis: 'newer', lines: [{ grams: '9.00' }] });
});

it('keeps two unknown spools apart', async () => {
  const unknown = { ...line, spool: null, channel: null, suggested_g: null, estimate_g: null };

  await open(confirm, facts({ lines: [unknown, unknown] }));
  await typeIn(gramsField(0), '5');

  expect(gramsField(0).value).toBe('5');
  expect(gramsField(1).value).toBe('');
});

it('quick rule 2 keeps separate unknown allocations with their own identities', async () => {
  const unknown = { ...line, spool: null, channel: null, suggested_g: null, estimate_g: null };
  await open(confirm, facts({ lines: [unknown, unknown] }));
  await typeIn(gramsField(0), '5');
  await typeIn(gramsField(1), '6');
  await press('Confirm good');
  await answerPreviews();
  const [saved] = saves();
  const lines = saved.request.body.lines;
  expect(lines).toMatchObject([{ grams: '5.00' }, { grams: '6.00' }]);
  expect(lines[0].line_id).toBeTruthy();
  expect(lines[1].line_id).not.toBe(lines[0].line_id);
});

it('takes the focus to the open line, also when it was saved as unknown', async () => {
  const saved = {
    result: 'good' as const,
    parts: [],
    lines: [
      {
        spool_id: 'black-a',
        channel: 1,
        grams: '4',
        provenance: 'manual' as const,
        after_weigh_in_g: null,
        part_after_unknown: false,
      },
      {
        spool_id: 'white',
        channel: 2,
        grams: null,
        provenance: 'manual' as const,
        after_weigh_in_g: null,
        part_after_unknown: false,
      },
    ],
    saved_at: null,
    before_the_end: false,
  };
  const white = { ...line, spool: { ...line.spool!, spool_id: 'white' }, channel: 2 };

  await open(
    { use: 'change', printId: 'print', startAt: 'first-open-line' },
    facts({ saved, lines: [line, white] }),
  );

  expect(document.activeElement).toBe(gramsField(1));
  expect(gramsField(1).value).toBe('');
  expect(gramsField(1).readOnly).toBe(false);
});

it('comes back from weighing with every field as it was', async () => {
  await open(confirm, facts({ can_weigh: true }));
  await press('Failed');
  await type('9');

  const note = element.querySelector<HTMLTextAreaElement>('#result-note')!;

  note.value = 'It came loose';
  note.dispatchEvent(new Event('input'));
  await settle();
  await press('Weigh a spool');
  fixture.debugElement.query(By.directive(WeighPanel)).componentInstance.finished.emit();
  await settle();
  await answerFacts(facts({ can_weigh: true, basis: 'weighed' }));

  expect(button('Failed').getAttribute('aria-pressed')).toBe('true');
  expect(gramsField().value).toBe('9');
  expect(element.querySelector<HTMLTextAreaElement>('#result-note')!.value).toBe('It came loose');
  expect(saves()).toEqual([]);
});

// --- The same print? ---------------------------------------------------------------------------------

function samePrint(other: string): ResultFormFacts['same_print'] {
  return {
    kind: 'by_hand',
    other_attempt_id: other,
    other_name: other,
    other_started_at: null,
    other_ended_by: null,
    other_is_counted: false,
    runs: 'ended',
  };
}

it('labels both records and compares known grams with unknown grams', async () => {
  await open(confirm, facts({ same_print: samePrint('first') }));
  http.expectOne('/api/v1/printer/attempts/first').flush({
    ...attempt,
    id: 'first',
    usage_lines: [{ grams: '7.25' }, { grams: null }],
  });
  await settle();

  const table = element.querySelector('app-same-print-question table')!;
  expect(
    [...table.querySelectorAll('th[scope="col"]')].map((cell) => cell.textContent.trim()),
  ).toEqual(['Detail', 'This record', 'Other record']);
  const grams = [...table.querySelectorAll('tbody tr')].find(
    (row) => row.querySelector('th')?.textContent === 'Filament used',
  );
  expect(grams?.textContent).toContain('Unknown');
  expect(grams?.textContent).toContain('7.25 g known, total unknown');
});

it.each([
  {
    lines: [
      { grams: '7.25', provenance: 'slicer' },
      { grams: '2.75', provenance: 'measured', after_weigh_in_g: '1.00' },
    ],
    words: '10.00 g including estimates',
  },
  {
    lines: [{ grams: null, after_weigh_in_g: '6.00' }, { grams: null }],
    words: 'At least 6.00 g after weighing, total unknown',
  },
  {
    lines: [
      { grams: '7.25', provenance: 'slicer' },
      { grams: null, after_weigh_in_g: '6.00' },
    ],
    words: '7.25 g including estimates. At least 6.00 g after weighing, total unknown',
  },
])('describes the source and limits of recorded grams as $words', async ({ lines, words }) => {
  await open(confirm, facts({ same_print: samePrint('first') }));
  http.expectOne('/api/v1/printer/attempts/first').flush({
    ...attempt,
    id: 'first',
    usage_lines: lines,
  });
  await settle();

  const grams = [...element.querySelectorAll('app-same-print-question tbody tr')].find(
    (row) => row.querySelector('th')?.textContent === 'Filament used',
  );

  expect(grams?.querySelectorAll('td')[1].textContent?.trim()).toBe(words);
});

it('asks about the next print after "They’re two prints"', async () => {
  await open(confirm, facts({ same_print: samePrint('first') }));
  await press('They’re two prints');
  http.expectOne(`${PRINT}/not-the-same`).flush(attempt);
  await settle();

  expect(button('They’re two prints')).toBeUndefined();

  await answerFacts(facts({ same_print: samePrint('second'), basis: 'second' }));

  expect(button('They’re two prints')).toBeDefined();
  await press('They’re two prints');

  const answer = http.expectOne(`${PRINT}/not-the-same`);

  expect(answer.request.body).toMatchObject({ other_attempt_id: 'second' });
  answer.flush(attempt);
  await settle();
  await answerFacts(facts({ basis: 'third' }));

  // Nothing was typed, so nothing is asked on leaving.
  await press('Later');
  expect(outcomes).toEqual([{ kind: 'later' }]);
});

/** A question about a second record, on a form with something typed, and "Merge them" pressed. */
async function mergeAfterTyping(): Promise<void> {
  await open(confirm, facts({ same_print: samePrint('first') }));
  answerOtherPrint();
  await settle();
  await type('9');
  await press('Merge them');
}

function answerOtherPrint(): void {
  http.expectOne('/api/v1/printer/attempts/first').flush({ ...attempt, id: 'first', version: 7 });
}

async function answerLeaveQuestion(label: string): Promise<void> {
  const dialog = TestBed.inject(FakeSurfaces).current!.element;

  expect(dialog.textContent).toContain('Leave without saving?');
  expect(dialog.textContent).toContain(
    'Your result for Test clip isn’t saved. Merging doesn’t keep it.',
  );
  [...dialog.querySelectorAll('button')].find((one) => one.textContent?.trim() === label)!.click();
  await settle();
}

it('asks before a merge closes a form with something typed', async () => {
  await mergeAfterTyping();
  await answerLeaveQuestion('Keep editing');

  http.expectNone(`${PRINT}/merge`);
  expect(gramsField().value).toBe('9');
  expect(outcomes).toEqual([]);
});

it('merges once the typed changes are let go', async () => {
  await mergeAfterTyping();
  await answerLeaveQuestion('Discard changes');

  // Still there until the merge has worked.
  expect(gramsField().value).toBe('9');

  http.expectOne(`${PRINT}/merge`).flush({ ...attempt, end: 'ended', undo_id: 'undo' });
  await settle();

  expect(outcomes).toMatchObject([{ kind: 'merged' }]);
});

it('says that it got no answer about merging, and keeps what was typed', async () => {
  await mergeAfterTyping();
  await answerLeaveQuestion('Discard changes');
  await settle(16_000);

  expect(TestBed.inject(ToastQueue).current()?.text).toBe(
    'No answer about merging the two prints. It may have worked.',
  );
  expect(gramsField().value).toBe('9');
});

const mergeRefusal = { code: 'disk_full', detail: 'The disk is full.', about_key: true };

const noSpace = { status: 507, statusText: 'Insufficient Storage' };

function toast() {
  return TestBed.inject(ToastQueue).current();
}

it('asks again before it merges after a refusal, and keeps what was typed until then', async () => {
  await open(confirm, facts({ same_print: samePrint('first') }));
  answerOtherPrint();
  await settle();
  await press('Merge them');
  http.expectOne(`${PRINT}/merge`).flush(mergeRefusal, noSpace);
  await settle();
  await type('9');
  toast()!.action!.run();
  await settle();

  http.expectNone(`${PRINT}/merge`);
  await answerLeaveQuestion('Keep editing');
  http.expectNone(`${PRINT}/merge`);
  expect(gramsField().value).toBe('9');
});

it('keeps what was typed when a merge is refused, also after "Discard changes"', async () => {
  await mergeAfterTyping();
  await answerLeaveQuestion('Discard changes');
  http.expectOne(`${PRINT}/merge`).flush(mergeRefusal, noSpace);
  await settle();

  expect(toast()?.text).toBe('The two prints aren’t merged. The disk is full.');
  expect(gramsField().value).toBe('9');
  expect(outcomes).toEqual([]);
});

it('takes no other answer while nobody knows whether the merge worked', async () => {
  await mergeAfterTyping();
  await answerLeaveQuestion('Discard changes');
  expect(http.match(`${PRINT}/merge`)).toHaveLength(1);
  await settle(16_000);

  expect(button('Merge them').getAttribute('aria-disabled')).toBe('true');
  await press('Merge them');
  await press('They’re two prints');
  expect(TestBed.inject(FakeSurfaces).current).toBeNull();
  http.expectNone(`${PRINT}/merge`);
  http.expectNone(`${PRINT}/not-the-same`);
});

it('finds with "Check again" that the merge worked', async () => {
  await mergeAfterTyping();
  await answerLeaveQuestion('Discard changes');
  http.match(`${PRINT}/merge`);
  await settle(16_000);

  lookUps.answer = { state: 'done', result: { id: 'print', undo_id: 'undo' } };
  toast()!.action!.run();
  await settle();
  http.match(PRINT).forEach((request) => request.flush({ ...attempt, end: 'ended' }));
  await settle();

  expect(outcomes).toMatchObject([{ kind: 'merged', printId: 'print' }]);
});

it('answers "Try again" about the print it was pressed for, not about a newer question', async () => {
  await open(confirm, facts({ same_print: samePrint('first') }));
  await press('They’re two prints');
  http.expectOne(`${PRINT}/not-the-same`).flush(mergeRefusal, noSpace);
  await settle();
  await askAboutAnother('second');
  toast()!.action!.run();
  await settle();

  const again = http.expectOne(`${PRINT}/not-the-same`);

  expect(again.request.body).toMatchObject({ other_attempt_id: 'first' });
  again.flush(attempt);
  await settle();

  // The newer question isn't answered with it.
  expect(button('They’re two prints')).toBeDefined();
});

/** The facts are read again, such as after a weighing, and ask about another print. */
async function askAboutAnother(other: string): Promise<void> {
  const sheet = fixture.debugElement.query(By.directive(ResultSheet)).componentInstance;

  sheet.reload.emit();
  await settle();
  await answerFacts(facts({ same_print: samePrint(other), basis: other }));
}

it('keeps what was typed for "They’re two prints", without asking', async () => {
  await open(confirm, facts({ same_print: samePrint('first') }));
  answerOtherPrint();
  await type('9');
  await press('They’re two prints');
  http.expectOne(`${PRINT}/not-the-same`).flush(attempt);
  await settle();
  await answerFacts(facts({ basis: 'apart' }));

  expect(TestBed.inject(FakeSurfaces).current).toBeNull();
  expect(gramsField().value).toBe('9');
});

it('tells which print is left after merging', async () => {
  await open(confirm, facts({ same_print: samePrint('first') }));
  http.expectOne('/api/v1/printer/attempts/first').flush({ ...attempt, id: 'first', version: 7 });
  await settle();
  await press('Merge them');

  const merge = http.expectOne(`${PRINT}/merge`);

  expect(merge.request.body).toMatchObject({ other_attempt_id: 'first', other_version: 7 });
  merge.flush({ ...attempt, end: 'ended', undo_id: 'undo' });
  await settle();

  expect(outcomes).toEqual([{ kind: 'merged', printId: 'print', runs: 'no' }]);
});

// --- Saved elsewhere, or no answer -------------------------------------------------------------------

it('offers no second confirmation of a print that is confirmed already', async () => {
  await open(confirm, facts(), {
    ...attempt,
    confirmed_at: '2026-01-15T18:40:00Z',
    owner_result: 'good',
    settlement_complete: true,
  });

  expect(button('Primary action')).toBeUndefined();

  await type('12.7');
  await press('Change what I confirmed');
  expect(gramsField().value).toBe('12.7');
  expect(button('Save change')).toBeDefined();
});

it('locks what was sent when no answer comes, and never says that it isn’t saved', async () => {
  await open(confirm);
  await type('9');
  await answerPreviews();
  await press('Primary action');
  expect(saves()).toHaveLength(1);
  await settle(16_000);

  expect(element.textContent).toContain('It may have worked');
  expect(element.textContent).not.toContain('isn’t saved');
  expect(gramsField().readOnly).toBe(true);

  await press('Close');
  expect(outcomes).toEqual([{ kind: 'later' }]);
});

// --- Values that change while the form waits ---------------------------------------------------------

it('takes the old "What this does" away as soon as something else is typed', async () => {
  await open(confirm);
  await type('4');
  await answerPreviews();
  expect(element.textContent).toContain('to 179 g');

  gramsField().value = '40';
  gramsField().dispatchEvent(new Event('input'));
  await settle();

  expect(element.textContent).not.toContain('to 179 g');
});

it('locks the fields while "What this does" is worked out for the save', async () => {
  await open(confirm);
  await type('4');
  await press('Primary action');

  expect(gramsField().readOnly).toBe(true);
  expect(button('Primary action').getAttribute('aria-busy')).toBe('true');

  gramsField().value = '1x';
  gramsField().dispatchEvent(new Event('input'));
  await settle();
  previews().forEach((request) => request.flush({ spools: [], is_saved_as: 'done' }));
  await settle();

  const [save] = saves();

  expect(save.request.body).toMatchObject({ lines: [{ grams: '4.00' }] });
});

it('quick rule 3 lets the second report wait after 1 confirm tap', async () => {
  await open(confirm, facts({ same_print: samePrint('other') }));
  await press('Confirm good');
  await answerPreviews();
  const [save] = saves();
  save.flush({ ...attempt, waiting_because: 'same_print' });
  await settle();
  expect(outcomes).toEqual([{ kind: 'not-counted', printId: 'print' }]);
});

it('keeps stable IDs for one typed colour and one untouched unknown colour', async () => {
  const unknown = { ...line, spool: null, channel: null, suggested_g: null, estimate_g: null };
  await open(confirm, facts({ lines: [unknown, unknown] }));
  await typeIn(gramsField(), '5');
  await press('Confirm good');
  const preview = previews().at(-1)!;
  const lines = preview.request.body.lines;
  expect(lines).toMatchObject([
    { grams: '5.00', line_id: expect.any(String) },
    { grams: null, line_id: expect.any(String) },
  ]);
  expect(lines[0].line_id).not.toBe(lines[1].line_id);
  preview.flush({ spools: [], is_saved_as: 'done', held_unknown_spool: true });
  await settle();
  expect(saves()[0].request.body.lines).toEqual(lines);
});
