import {
  AFTER_TYPING_MS,
  DRAFT_FORM,
  answerPreviews,
  attempt,
  button,
  confirm,
  effect,
  element,
  facts,
  http,
  open,
  outcomes,
  press,
  previews,
  saves,
  setUpResultForm,
  settle,
  type,
} from './result-form-testing';

setUpResultForm();

it('saves what it was filled with, once, and says how to undo it', async () => {
  await open(confirm);
  await settle(AFTER_TYPING_MS);
  await answerPreviews();

  const main = button('Confirm print');

  await press('Confirm print');
  main.click();
  await settle();

  const [save, ...others] = saves();

  expect(others).toEqual([]);
  expect(save.request.headers.get('Idempotency-Key')).toBeTruthy();
  expect(save.request.body).toMatchObject({
    version: 3,
    basis: 'seen',
    result: 'good',
    lines: [{ spool_id: 'black-a', grams: '4.00', provenance: 'slicer' }],
  });

  save.flush({ ...attempt, owner_result: 'good', settlement_complete: true, undo_id: 'undo' });
  await settle();

  expect(outcomes).toEqual([
    { kind: 'saved', printId: 'print', stillOpen: false, undoEventId: 'undo' },
  ]);
});

it('keeps what was typed after a refusal, and tries again with a new key', async () => {
  await open(confirm);
  await type('9');
  await answerPreviews();
  await press('Confirm print');

  const [first] = saves();

  first.flush(
    { code: 'disk_full', detail: 'The disk is full.', about_key: true },
    { status: 507, statusText: 'Insufficient Storage' },
  );
  await settle();

  expect(element.querySelector<HTMLInputElement>('input[data-grams]')!.value).toBe('9');
  expect(element.textContent).toContain('The disk is full.');

  await press('Confirm print');

  const [second] = saves();

  expect(second.request.headers.get('Idempotency-Key')).not.toBe(
    first.request.headers.get('Idempotency-Key'),
  );
  second.flush({ ...attempt, owner_result: 'good', settlement_complete: true });
  await settle();
});

it('asks for grams instead of saving an empty field', async () => {
  await open(confirm);
  await type('');
  await press('Confirm print');

  expect(saves()).toEqual([]);
  expect(element.textContent).toContain('Fill in the grams');
});

it('only warns at first when a spool should not hold that much', async () => {
  await open(confirm);
  await type('240');
  await answerPreviews(effect('57'));
  await press('Confirm print');

  expect(saves()).toEqual([]);

  await press('Save anyway');

  expect(saves()).toHaveLength(1);
});

it('never lets an older "What this does" replace a newer one', async () => {
  await open(confirm);
  await type('9');

  const [older] = previews();

  await type('10');

  const [newer] = previews();

  newer.flush({ ...effect(), spools: [{ ...effect().spools[0], after_g: '173' }] });
  await settle();
  older.flush(effect());
  await settle();

  expect(element.textContent).toContain('to 173 g');
});

it('logs a print that still runs with its spool and no grams', async () => {
  await open({ use: 'log', about: { name: 'Desk hook' } });
  await press('Still printing');
  http.match(DRAFT_FORM).forEach((request) => request.flush(facts()));
  await settle();
  await press('Save print');
  previews('/api/v1/printer/attempts/preview').forEach((request) => request.flush(effect()));
  await settle();

  const save = http.expectOne('/api/v1/printer/attempts');

  expect(save.request.body).toMatchObject({
    name: 'Desk hook',
    status: 'started',
    lines: [{ spool_id: 'black-a', grams: null }],
  });
  expect(save.request.body.result).toBeUndefined();
});

it('refuses a photo over 25 MB without sending it', async () => {
  await open(confirm);

  const picker = element.querySelector<HTMLInputElement>('input[type=file]')!;
  const photo = new File(['x'], 'clip.jpg', { type: 'image/jpeg' });

  Object.defineProperty(photo, 'size', { value: 25 * 1024 * 1024 + 1 });
  Object.defineProperty(picker, 'files', { value: [photo] });
  picker.dispatchEvent(new Event('change'));
  await settle();

  expect(picker.accept).toBe('image/jpeg,image/png');
  expect(element.textContent).toContain('The limit is 25 MB.');
  http.expectNone('/api/v1/printer/uploads/print-photos');
});
