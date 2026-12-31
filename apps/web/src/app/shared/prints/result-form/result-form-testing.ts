/** Set-up for the specs of the form: synthetic facts, and the form with a server that a test plays. */
import { provideHttpClient } from '@angular/common/http';
import {
  HttpTestingController,
  TestRequest,
  provideHttpClientTesting,
} from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { afterEach, beforeEach, expect, vi } from 'vitest';

import { fakeSaving, forgetKeptSaves } from '../../../core/saves/save-testing';
import { FORM_SURFACES } from '../../ui/forms';
import { FakeSurfaces } from '../../ui/forms/fake-surfaces';
import { Surfaces } from '../../ui/surface';
import type { AttemptView, ResultEffect, ResultFormFacts, SpoolRef } from './api-types';
import { PrintResultForms } from './print-result-forms';
import { PrintResultForm } from './result-form';
import type { ResultFormInput, ResultFormOutcome } from './result-form-types';

export const PRINT = '/api/v1/printer/attempts/print';

export const DRAFT_FORM = '/api/v1/printer/attempts/draft-form';

/** Longer than the wait for "What this does". */
export const AFTER_TYPING_MS = 600;

export const spool = {
  spool_id: 'black-a',
  label: 'Black A',
  code: 'B-01',
  material: 'PETG',
  colour_name: 'black',
  colour_hex: '#111111',
};

export const blackC: SpoolRef = { ...spool, spool_id: 'black-c', label: 'Black C', code: 'B-02' };

export const white: SpoolRef = { ...spool, spool_id: 'white', label: 'White', code: 'W-01' };

export function facts(changes: Partial<ResultFormFacts> = {}): ResultFormFacts {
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

export const attempt = {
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

export function effect(over: string | null = null): ResultEffect {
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
    plan: null,
  };
}

export let fixture: ComponentFixture<PrintResultForm>;
export let element: HTMLElement;
export let http: HttpTestingController;
export let outcomes: ResultFormOutcome[];

export let lookUps: ReturnType<typeof fakeSaving>['lookUps'];

export let session: ReturnType<typeof fakeSaving>['session'];

/** Call once in every spec file. */
export function setUpResultForm(): void {
  beforeEach(prepare);
  afterEach(cleanUp);
}

function prepare(): void {
  const saving = fakeSaving();

  session = saving.session;
  lookUps = saving.lookUps;
  vi.useFakeTimers();

  TestBed.configureTestingModule({
    providers: [
      provideRouter([]),
      provideHttpClient(),
      provideHttpClientTesting(),
      { provide: Surfaces, useExisting: FakeSurfaces },
      { provide: FORM_SURFACES, useExisting: FakeSurfaces },
      ...saving.providers,
    ],
  });
}

function cleanUp(): void {
  forgetKeptSaves();
  vi.useRealTimers();
}

export async function settle(ms = 0): Promise<void> {
  await vi.advanceTimersByTimeAsync(ms);
  TestBed.tick();
  await vi.advanceTimersByTimeAsync(20);
}

export async function open(
  input: ResultFormInput,
  shown = facts(),
  print = attempt,
): Promise<void> {
  fixture = TestBed.createComponent(PrintResultForm);
  element = fixture.nativeElement;
  http = TestBed.inject(HttpTestingController);
  outcomes = [];
  fixture.componentInstance.outcome.subscribe((outcome) => outcomes.push(outcome));
  fixture.componentRef.setInput('input', input);
  fixture.componentRef.setInput('host', 'page');
  await settle();
  await answerFacts(shown, print);
  spoolRequests = http.match('/api/v1/filament');
}

export let spoolRequests: TestRequest[] = [];

/** Chooses a spool in the list that the button opens. */
export async function chooseSpool(opener: HTMLElement, chosen: SpoolRef): Promise<void> {
  const { spool_id: id, ...named } = chosen;
  const row = { spool: { id, ...named, is_demo: true }, amount: { net_g: null } };

  spoolRequests.forEach((request) => request.flush({ items: [row] }));
  spoolRequests = [];
  await settle();
  opener.click();
  await settle();

  const list = TestBed.inject(FakeSurfaces).current!.element;
  const option = [...list.querySelectorAll<HTMLElement>('[role=option]')].find((one) =>
    one.textContent?.includes(chosen.label),
  );

  option!.click();
  await settle();
}

/** The same form in a drawer, or on a phone in a page. Its outcome goes to `outcomes` too. */
export async function openInDrawer(
  input: ResultFormInput,
  isPhone = false,
  shown = facts(),
): Promise<void> {
  const surfaces = TestBed.inject(FakeSurfaces);

  surfaces.isPhone.set(isPhone);
  http = TestBed.inject(HttpTestingController);
  outcomes = [];

  void TestBed.inject(PrintResultForms)
    .open(input, document.body)
    .then((outcome) => outcomes.push(outcome));

  element = surfaces.current!.element;
  await settle();
  await answerFacts(shown);
}

/** Answers what the form asks to fill itself with, on opening and when it reads that again. */
export async function answerFacts(shown = facts(), print = attempt): Promise<void> {
  const asked = [DRAFT_FORM, `${PRINT}/form`, PRINT].flatMap((url) =>
    http.match(url).filter((request) => !request.cancelled),
  );

  expect(asked.length).toBeGreaterThan(0);
  asked.forEach((request) => request.flush(request.request.url === PRINT ? print : shown));
  await settle();
}

export async function type(value: string): Promise<void> {
  await typeIn(gramsField(), value);
}

export function gramsField(line = 0): HTMLInputElement {
  return element.querySelectorAll<HTMLInputElement>('input[data-grams]')[line];
}

export async function typeIn(field: HTMLInputElement, value: string): Promise<void> {
  field.value = value;
  field.dispatchEvent(new Event('input'));
  await settle(AFTER_TYPING_MS);
}

export function button(label: string): HTMLButtonElement {
  // F3 still addresses the original name. Detailed tests use the current primary action.
  if (label === 'Confirm print' || label === 'Primary action') {
    return element.querySelectorAll<HTMLButtonElement>('[data-result-save]')[0];
  }

  return [...element.querySelectorAll('button')].find((one) =>
    one.textContent?.trim().startsWith(label),
  )!;
}

export async function press(label: string): Promise<void> {
  button(label).click();
  await settle();
}

export function previews(url = `${PRINT}/confirm/preview`) {
  return http.match(url).filter((request) => !request.cancelled);
}

export async function answerPreviews(body = effect()): Promise<void> {
  previews().forEach((request) => request.flush(body));
  await settle();
}

export const confirm: ResultFormInput = { use: 'confirm', printId: 'print' };

export function saves() {
  return http.match(`${PRINT}/confirm`);
}

export const refusal = { status: 409, statusText: 'Conflict' };

/** "Something changed since this form was opened". */
export const formChanged = {
  code: 'form_changed',
  detail: 'Something changed since this form was opened. Look at it once more.',
  about_key: true,
};
