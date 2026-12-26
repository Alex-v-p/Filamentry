import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { fakeSaving, forgetKeptSaves } from '../../../core/saves/save-testing';
import { FORM_SURFACES } from '../../ui/forms';
import { FakeSurfaces } from '../../ui/forms/fake-surfaces';
import { Surfaces } from '../../ui/surface';
import type { AttemptView, ResultEffect, ResultFormFacts } from './api-types';
import { PrintResultForm } from './result-form';
import type { ResultFormInput, ResultFormOutcome } from './result-form-types';

const PRINT = '/api/v1/printer/attempts/print';

/** Longer than the wait for "What this does". */
const AFTER_TYPING_MS = 600;

const spool = {
  spool_id: 'black-a',
  label: 'Black A',
  code: 'B-01',
  material: 'PETG',
  colour_name: 'black',
  colour_hex: '#111111',
};

function facts(changes: Partial<ResultFormFacts> = {}): ResultFormFacts {
  return {
    attempt_id: 'print',
    version: 3,
    basis: 'seen',
    said: 'finished',
    end: { ended_by: '2026-01-15T18:30:00Z', earliest_at: '2026-01-15T18:30:00Z', is_seen: true },
    parts: [],
    unrecognised_objects: [],
    lines: [
      {
        spool,
        channel: 1,
        suggested_g: '4',
        estimate_g: '4',
        origin: 'slicer',
        shape_not_checked: false,
        waste_missing: false,
      },
    ],
    same_print: null,
    proposal: null,
    saved: null,
    camera_picture: false,
    can_weigh: false,
    is_demo: true,
    ...changes,
  };
}

const attempt = {
  id: 'print',
  version: 3,
  origin: 'observed',
  state: 'succeeded',
  label: 'Test clip',
  notes: null,
  owner_result: null,
  confirmed_at: null,
  waiting_because: null,
  usage_confirmed: false,
  settlement_complete: false,
  settlement_number: null,
  suggested_lines: [],
  started_at: null,
} as unknown as AttemptView;

function effect(over: string | null = null): ResultEffect {
  return {
    spools: [
      {
        spool,
        before_g: '183',
        after_g: '179',
        after_is_at_most: false,
        released_g: '0',
        over_by_g: over,
        new_plates_g: null,
        is_held: false,
      },
    ],
    is_saved_as: 'done',
    held_unknown_spool: false,
  };
}

let fixture: ComponentFixture<PrintResultForm>;
let element: HTMLElement;
let http: HttpTestingController;
let outcomes: ResultFormOutcome[];

beforeEach(() => {
  vi.useFakeTimers();

  TestBed.configureTestingModule({
    providers: [
      provideRouter([]),
      provideHttpClient(),
      provideHttpClientTesting(),
      { provide: Surfaces, useExisting: FakeSurfaces },
      { provide: FORM_SURFACES, useExisting: FakeSurfaces },
      ...fakeSaving().providers,
    ],
  });
});

afterEach(() => {
  forgetKeptSaves();
  vi.useRealTimers();
});

async function settle(ms = 0): Promise<void> {
  await vi.advanceTimersByTimeAsync(ms);
  fixture.detectChanges();
  await vi.advanceTimersByTimeAsync(20);
}

async function open(input: ResultFormInput, shown = facts()): Promise<void> {
  fixture = TestBed.createComponent(PrintResultForm);
  element = fixture.nativeElement;
  http = TestBed.inject(HttpTestingController);
  outcomes = [];
  fixture.componentInstance.outcome.subscribe((outcome) => outcomes.push(outcome));
  fixture.componentRef.setInput('input', input);
  fixture.componentRef.setInput('host', 'page');
  await settle();

  if (input.use === 'log') {
    http.expectOne('/api/v1/printer/attempts/draft-form').flush(shown);
  } else {
    http.expectOne(`${PRINT}/form`).flush(shown);
    http.expectOne(PRINT).flush(attempt);
  }

  await settle();
  http.match('/api/v1/filament');
}

async function type(value: string): Promise<void> {
  const field = element.querySelector<HTMLInputElement>('input[data-grams]')!;

  field.value = value;
  field.dispatchEvent(new Event('input'));
  await settle(AFTER_TYPING_MS);
}

function button(label: string): HTMLButtonElement {
  return [...element.querySelectorAll('button')].find((one) =>
    one.textContent?.trim().startsWith(label),
  )!;
}

async function press(label: string): Promise<void> {
  button(label).click();
  await settle();
}

function previews(url = `${PRINT}/confirm/preview`) {
  return http.match(url).filter((request) => !request.cancelled);
}

async function answerPreviews(body = effect()): Promise<void> {
  previews().forEach((request) => request.flush(body));
  await settle();
}

const confirm: ResultFormInput = { use: 'confirm', printId: 'print' };

function saves() {
  return http.match(`${PRINT}/confirm`);
}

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
  http.match('/api/v1/printer/attempts/draft-form').forEach((request) => request.flush(facts()));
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
