import { FakeSurfaces } from '../../ui/forms/fake-surfaces';
import { TestBed } from '@angular/core/testing';

import { FitQuestion } from './fit-question';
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
  spoolRequests,
  settle,
  type,
  typeIn,
} from './result-form-testing';

setUpResultForm();

it('gives the fit question only its three visible choices with phone-height targets', () => {
  const fixture = TestBed.createComponent(FitQuestion);
  fixture.componentRef.setInput('fit', 'untested');
  fixture.detectChanges();

  const group = (fixture.nativeElement as HTMLElement).querySelector('[role=group]')!;
  const choices = [...group.children];

  expect(group.classList.contains('self-start')).toBe(true);
  expect(choices.map((choice) => choice.textContent?.trim())).toEqual([
    'Fits',
    'Doesn’t fit',
    'Not sure yet',
  ]);
  expect(choices.every((choice) => choice.classList.contains('min-h-11'))).toBe(true);
});

it('saves what it was filled with, once, and says how to undo it', async () => {
  await open(confirm);
  await settle(AFTER_TYPING_MS);
  await answerPreviews();

  const main = button('Primary action');

  await press('Primary action');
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
  await press('Primary action');

  const [first] = saves();

  first.flush(
    { code: 'disk_full', detail: 'The disk is full.', about_key: true },
    { status: 507, statusText: 'Insufficient Storage' },
  );
  await settle();

  expect(element.querySelector<HTMLInputElement>('input[data-grams]')!.value).toBe('9');
  expect(element.textContent).toContain('The disk is full.');

  await press('Primary action');

  const [second] = saves();

  expect(second.request.headers.get('Idempotency-Key')).not.toBe(
    first.request.headers.get('Idempotency-Key'),
  );
  second.flush({ ...attempt, owner_result: 'good', settlement_complete: true });
  await settle();
});

it('quick rule 2 sends explicitly cleared grams as unknown', async () => {
  await open(confirm);
  await type('');
  await press('Primary action');

  await answerPreviews();
  expect(saves()[0].request.body.lines).toMatchObject([{ grams: null }]);
});

it('only warns at first when a spool should not hold that much', async () => {
  await open(confirm);
  await type('240');
  await answerPreviews({ ...effect('57'), overdraw_tokens: ['shown-warning'] });
  await press('Primary action');

  expect(saves()).toEqual([]);

  await press('Do it anyway');

  const sent = saves();
  expect(sent).toHaveLength(1);
  expect(sent[0].request.body.override_tokens).toEqual(['shown-warning']);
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

it('quick rule 2 previews anonymous as well as named prints', async () => {
  await open({ use: 'log' });
  await settle(AFTER_TYPING_MS);

  const preview = '/api/v1/printer/attempts/preview';
  http.expectOne(preview).flush(effect());

  const name = element.querySelector<HTMLInputElement>('app-printed-field input')!;
  await typeIn(name, 'Desk hook');
  http.expectOne(preview).flush(effect());
});

it('logs a print that still runs with its spool and no grams', async () => {
  await open({ use: 'log', about: { name: 'Desk hook' } });
  await press('Still printing');
  http.match(DRAFT_FORM).forEach((request) => request.flush(facts()));
  await settle();
  await press('Primary action');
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

/** Plate 03 was printed before; plate 06 is what the accepted plan still wants. */
async function openLogOfModel(about: object): Promise<void> {
  await open({ use: 'log', about });
  http.expectOne('/api/v1/library/models/model-1').flush({ name: 'Rail', parts: [] });
  http.expectOne('/api/v1/imports/models/model-1/plates').flush({
    plates: [
      { plate_id: 'plate-3', name: 'Plate 03', plan: null },
      { plate_id: 'plate-6', name: 'Plate 06', plan: { plate: { planned_run_id: 'run-6' } } },
    ],
  });
  await settle();
}

async function savedStillPrinting(runId?: string): Promise<unknown> {
  await press('Still printing');
  previews(DRAFT_FORM).forEach((request) => request.flush(facts()));
  await settle();
  await press('Primary action');
  previews('/api/v1/printer/attempts/preview').forEach((request) => request.flush(effect()));
  await settle();

  if (runId) {
    const recorded = http.expectOne(`/api/v1/planner/runs/${runId}/record`);
    expect(recorded.request.body.action).toBe('started');
    http.expectNone('/api/v1/printer/attempts');
    return recorded.request.body;
  }
  return http.expectOne('/api/v1/printer/attempts').request.body;
}

it('names only the plate that is chosen: the server says which planned print it is', async () => {
  await openLogOfModel({ modelId: 'model-1' });
  await press('Plate 06, in your plan');

  expect(await savedStillPrinting()).toMatchObject({ plate_id: 'plate-6', planned_run_id: null });
});

it('names the planned print it was opened from', async () => {
  await openLogOfModel({ modelId: 'model-1', plateId: 'plate-6', plannedRunId: 'run-6' });

  expect(await savedStillPrinting('run-6')).toMatchObject({
    plate_id: 'plate-6',
    planned_run_id: 'run-6',
  });
});

it('shows the plate it was opened from by its name, without a stray comma', async () => {
  await open({
    use: 'log',
    about: { plateId: 'plate-6', plannedRunId: 'run-6', name: 'Front hood and grille' },
  });

  const field = element.querySelector('app-printed-field')!;
  const note = field.querySelector('p')!;

  expect(field.querySelector<HTMLInputElement>('input')!.value).toBe('Front hood and grille');
  expect(note.textContent.trim()).toBe('From your library');
  expect(await savedStillPrinting('run-6')).toMatchObject({
    name: 'Front hood and grille',
    plate_id: 'plate-6',
    planned_run_id: 'run-6',
  });
});

it('drops the planned print it was opened from when another plate is chosen', async () => {
  await openLogOfModel({ modelId: 'model-1', plateId: 'plate-9', plannedRunId: 'run-9' });
  await press('Plate 03');

  expect(await savedStillPrinting()).toMatchObject({ plate_id: 'plate-3', planned_run_id: null });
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

it('offers the override beside the exact discrepancy already seen on the card', async () => {
  const warning = effect('57');
  const repair = {
    ...confirm,
    initialAction: 'good' as const,
    warned: { basis: 'seen', spools: warning.spools },
  };
  await open(repair);
  await settle(AFTER_TYPING_MS);
  await answerPreviews({ ...warning, overdraw_tokens: ['fresh'] });
  expect(element.textContent).toContain('183 g left');
  await press('Do it anyway');
  expect(saves()[0].request.body.override_tokens).toEqual(['fresh']);
});

it('can register a real spool from an empty pick list and return to the print', async () => {
  await open(
    { use: 'log' },
    facts({
      said: 'by_hand',
      is_demo: false,
      lines: [{ ...facts().lines[0], spool: null, suggested_g: null, estimate_g: null }],
    }),
  );
  spoolRequests.forEach((r) => r.flush({ items: [] }));
  await settle();
  await press('Choose');
  const surface = TestBed.inject(FakeSurfaces);
  const add = [...surface.current!.element.querySelectorAll<HTMLElement>('[role=option]')].find(
    (o) => o.textContent?.includes('Add a spool'),
  );
  expect(add).toBeDefined();
  add!.click();
  await vi.dynamicImportSettled();
  await settle();
  expect(surface.current!.element.textContent).toContain('Add spool');
});
