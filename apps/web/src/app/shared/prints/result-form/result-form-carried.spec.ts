/** What was typed when the lines of the form change: another plate, a slot that got a name, a swap. */
import type { FormLine, ResultFormFacts, SpoolRef } from './api-types';
import {
  answerFacts,
  answerPreviews,
  attempt,
  blackC,
  chooseSpool,
  confirm,
  effect,
  element,
  facts,
  fixture,
  formChanged,
  button,
  gramsField,
  http,
  open,
  press,
  previews,
  refusal,
  saves,
  setUpResultForm,
  settle,
  spool,
  type,
  typeIn,
  white,
} from './result-form-testing';

setUpResultForm();

const [estimated] = facts().lines;

function line(of: SpoolRef | null, channel: number | null, estimate: string | null = '21.54') {
  return { ...estimated, spool: of, channel, suggested_g: estimate, estimate_g: estimate };
}

function withLines(...lines: FormLine[]): ResultFormFacts {
  return facts({ basis: 'newer', lines });
}

/** The save is refused because something came in between; the form reads its facts again. */
async function readAgain(now: ResultFormFacts) {
  await press('Primary action');
  await answerPreviews();
  const [first] = saves();
  first.flush(formChanged, refusal);
  await settle();
  await answerFacts(now);
  return first.request.body.lines;
}

const log = { use: 'log', about: { name: 'Desk hook' } } as const;

/** Another start gives the log other lines, as another plate does. */
async function changeDraft(now: ResultFormFacts, time = '18:00'): Promise<void> {
  const [day, at] = element.querySelectorAll<HTMLInputElement>('app-times-fields input');

  await typeIn(day, '15 Jan 2026');
  day.dispatchEvent(new Event('blur'));
  await typeIn(at, time);
  at.dispatchEvent(new Event('blur'));
  await settle();
  http
    .match('/api/v1/printer/attempts/preview')
    .filter((request) => !request.cancelled)
    .forEach((request) => request.flush(effect()));
  await answerFacts(now);
}

it('keeps the grams of an unknown spool in the log when the plate names the spool', async () => {
  await open(log, withLines(line(null, null, null)));
  await type('9');
  await changeDraft(withLines(line(spool, 1)));

  expect(gramsField().value).toBe('9');
});

it('keeps the grams of a slot that got a name', async () => {
  await open(confirm, withLines(line(null, 1, null)));
  await type('9');
  await readAgain(withLines(line(spool, 1)));

  expect(gramsField().value).toBe('9');

  await press('Primary action');
  await answerPreviews();

  expect(saves()[0].request.body.lines).toMatchObject([
    { spool_id: 'black-a', channel: 1, grams: '9.00', provenance: 'manual' },
  ]);
});

it('names grams of a spool that is gone, and brings them back with its line', async () => {
  await open(log, withLines(line(spool, 1)));
  await type('9');
  await changeDraft(withLines(line(white, 2, '6')));

  // White never had these grams, so it has its own estimate.
  expect(gramsField().value).toBe('6');
  expect(element.textContent).toContain('You entered 9 g for Black A.');

  await changeDraft(withLines(line(white, 2, '6'), line(spool, 1)), '18:05');
  expect(gramsField(0).value).toBe('6');
  expect(gramsField(1).value).toBe('9');
  expect(element.textContent).not.toContain('You entered 9 g for Black A.');
});

it('brings grams back that had no line, once their spool has one again', async () => {
  await open(log, withLines(line(spool, 1), line(white, 2)));
  await typeIn(gramsField(0), '9');
  await typeIn(gramsField(1), '5');
  await changeDraft(withLines(line(spool, 1)));
  expect(element.textContent).toContain('You entered 5 g for White.');

  await changeDraft(withLines(line(spool, 1), line(white, 2)), '18:05');
  expect(gramsField(0).value).toBe('9');
  expect(gramsField(1).value).toBe('5');
});

it('never gives 0 g of an unknown spool to the spool that was there already', async () => {
  await open(confirm, withLines(line(spool, 1), line(null, 1, null)));
  await typeIn(gramsField(1), '0');
  await readAgain(withLines(line(spool, 1)));

  expect(gramsField().value).toBe('21.54');
  expect(element.textContent).toContain('You entered 0 g for Unknown spool.');
});

it('gives the grams of one unknown spool to neither of two colours, nor an estimate', async () => {
  await open(log, withLines(line(null, null, null)));
  await type('9');
  await changeDraft(withLines(line(spool, 1), line(white, 2, '6')));

  expect(gramsField(0).value).toBe('');
  expect(gramsField(1).value).toBe('');
  expect(element.textContent).toContain('You entered 9 g for Unknown spool.');

  // The unknown place is there again.
  await changeDraft(withLines(line(null, null, null)), '18:05');
  expect(gramsField().value).toBe('9');
});

it('gives the grams of one unknown spool to neither of two unknown ones', async () => {
  await open(log, withLines(line(null, null, null)));
  await type('9');
  await changeDraft(withLines(line(null, null, null), line(null, null, null)));

  expect(gramsField(0).value).toBe('');
  expect(gramsField(1).value).toBe('');
});

it('names grams that no line has room for', async () => {
  await open(confirm, withLines(line(spool, 1), line(white, 2)));
  await typeIn(gramsField(0), '9');
  await typeIn(gramsField(1), '5');
  await readAgain(withLines(line(spool, 1)));

  expect(gramsField().value).toBe('9');
  expect(element.textContent).toContain('You entered 5 g for White.');
});

it('never gives one of two unknown spools the grams of the other', async () => {
  await open(log, withLines(line(null, null, null), line(null, null, null)));
  await typeIn(gramsField(0), '5');
  await changeDraft(withLines(line(spool, 1), line(null, null, null)));

  expect(gramsField(0).value).toBe('');
  expect(gramsField(1).value).toBe('');
  expect(element.textContent).toContain('You entered 5 g for Unknown spool.');
});

it('moves an added spool to its own line once the print has one', async () => {
  await open(confirm, withLines(line(spool, 1)));
  await chooseSpool(button('Add another spool'), blackC);
  await answerPreviews();
  await typeIn(gramsField(1), '3');
  const before = await readAgain(withLines(line(spool, 1), line(blackC, 2)));

  expect(element.querySelectorAll('app-filament-line')).toHaveLength(2);
  expect(gramsField(1).value).toBe('3');
  expect(before[1].line_id).toEqual(expect.any(String));
  await press('Primary action');
  await answerPreviews();
  expect(saves()[0].request.body.lines[1].line_id).toBe(before[1].line_id);
});

it('keeps the spool that the owner chose for a slot', async () => {
  await open(confirm, withLines(line(null, 1, null)));
  await chooseSpool(button('Choose'), blackC);
  await type('9');
  await answerPreviews();
  await readAgain(withLines(line(spool, 1)));

  expect(element.querySelector('app-filament-line')!.textContent).toContain('Black C');
  expect(gramsField().value).toBe('9');
});

it('keeps the grams when the form is opened again after no answer and the slot got a name', async () => {
  await open(confirm, withLines(line(null, 1, null)));
  await type('9');
  await answerPreviews();
  await press('Primary action');
  expect(saves()).toHaveLength(1);
  await settle(16_000);
  fixture.destroy();

  await open(confirm, withLines(line(spool, 1)));

  expect(gramsField().value).toBe('9');
});

it('refuses to drop 9 g on a new two-colour plate until explicitly discarded', async () => {
  await open(log, withLines(line(null, null, null)));
  await type('9');
  await changeDraft(withLines(line(spool, 1), line(white, 2)));
  await settle(600);
  expect(
    http.match('/api/v1/printer/attempts/preview').filter((request) => !request.cancelled),
  ).toHaveLength(0);
  await press('Save as good');
  http.expectNone('/api/v1/printer/attempts');
  const summary = element.querySelector('app-submit-summary')!;
  const announcement = summary.querySelector('[aria-live]')!;
  const firstAttempt = announcement.textContent;
  expect(firstAttempt).toContain('earlier grams');
  expect(summary.querySelector('button')!.textContent).toContain('earlier grams');
  expect(element.textContent).toContain('You entered 9 g for Unknown spool.');
  expect(button('Discard 9 g').getAttribute('aria-invalid')).toBe('true');
  await press('Discard 9 g');
  expect(element.textContent).not.toContain('You entered 9 g for Unknown spool.');
  // F2 announces once per attempt. Editing clears the visible error without repeating speech.
  expect(announcement.textContent).toBe(firstAttempt);
  expect(summary.textContent).toBe(firstAttempt);
  expect(summary.querySelector('button')).toBeNull();

  await press('Save as good');
  previews('/api/v1/printer/attempts/preview').forEach((request) => request.flush(effect()));
  await settle();
  const save = http.expectOne('/api/v1/printer/attempts');
  expect(save.request.body.lines).toMatchObject([
    { spool_id: spool.spool_id, channel: 1, grams: '21.54', provenance: 'slicer' },
    { spool_id: white.spool_id, channel: 2, grams: '21.54', provenance: 'slicer' },
  ]);
  save.flush({ ...attempt, owner_result: 'good', settlement_complete: true });
  await settle();
  expect(summary.textContent).not.toContain('earlier grams');
});
