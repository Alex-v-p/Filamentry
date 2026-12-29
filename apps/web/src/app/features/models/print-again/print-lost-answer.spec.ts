/* A save of Print again without an answer, over the real model page and its addresses. */
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Component, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { SessionStore } from '../../../core/auth/session-store';
import { PendingSaves } from '../../../core/saves/pending-saves';
import { forgetKeptSaves } from '../../../core/saves/save-testing';
import { modelLinks } from '../data/model-links';
import { modelsRoutes } from '../models.routes';
import { PrintMemory } from './print-memory';
import { answerOf } from './print-testing';
import type { FigureSet, PrintAgain } from './print-types';

const PRINT_AGAIN = '/api/v1/catalogue/models/m1/print-again';

const PAGE = '/api/v1/catalogue/models/m1/page';

const PLATES = '/api/v1/imports/revisions/b/plates';

const MODEL_URL = modelLinks.model('m1');

const DRAWER_URL = modelLinks.printAgain('m1');

const NO_ANSWER = 'No answer. It may have worked.';

const NO_ANSWER_FIGURES = 'No answer about saving the figures';

@Component({ template: 'Another page' })
class AnotherPage {}

/** Only what the frame and the plates need; the other sections may stay without an answer. */
const page = {
  model: {
    id: 'm1',
    name: 'Sleeve',
    version: 1,
    basis: 'x',
    description: null,
    description_origin: null,
    notes: null,
    creator: null,
    licence: null,
    other_names: [],
    collections: [],
    tags: [],
    own_tags_only: false,
    links: [],
    related: [],
    same_file: [],
    is_favourite: false,
    is_archived: false,
    is_demo: false,
    is_simple: true,
    only_part_id: 'p',
  },
  shown: 'b',
  in_use: 'b',
  owner_chose: false,
  rev_missing: false,
  revisions: [],
  size: null,
  material: null,
  parts: null,
  next_revision_label: 'c',
  has_good_print: false,
  can: { print_again: null, archive: null, delete_revision: 'last_revision' },
  button: 'print_again',
};

// Each test loads the whole model page several times. One that ran out of time would go on in the
// document of the next test file.
vi.setConfig({ testTimeout: 20_000 });

describe('a save of Print again without an answer', () => {
  let http: HttpTestingController;

  let harness: RouterTestingHarness;

  beforeEach(() => forgetKeptSaves());

  afterEach(() => {
    forgetKeptSaves();
    document.body.innerHTML = '';
  });

  /** Also what a reload does: everything of the app is new, and only the storage of the tab stays. */
  async function load(url: string): Promise<void> {
    TestBed.resetTestingModule();
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([
          { path: 'models', children: modelsRoutes },
          { path: 'other/page', component: AnotherPage },
        ]),
        { provide: SessionStore, useValue: { state: signal('signed_in') } },
      ],
    });
    http = TestBed.inject(HttpTestingController);
    harness = await RouterTestingHarness.create(url);
    await settle();
  }

  async function settle(): Promise<void> {
    for (let turn = 0; turn < 3; turn++) {
      harness.detectChanges();
      await new Promise((resolve) => setTimeout(resolve));
    }

    harness.detectChanges();
  }

  /** Waits past the 400 ms after a change, and answers the page and the drawer. */
  async function answerAll(answer = answerOf()): Promise<void> {
    await new Promise((resolve) => setTimeout(resolve, 450));
    open(PAGE).forEach((one) => one.flush(page));
    open(PRINT_AGAIN).forEach((one) => one.flush(answer));
    await settle();
  }

  function open(url: string) {
    return http.match((one) => one.url === url).filter((one) => !one.cancelled);
  }

  async function goTo(url: string): Promise<void> {
    await TestBed.inject(Router).navigateByUrl(url);
    await settle();
    await answerAll();
  }

  function button(name: string): HTMLButtonElement {
    return [...document.querySelectorAll('button')].find(
      (one) => one.textContent!.trim() === name,
    )!;
  }

  async function press(name: string): Promise<void> {
    button(name).click();
    await settle();
  }

  async function type(label: string, value: string): Promise<void> {
    const field = document.querySelector<HTMLInputElement>(`input[aria-label^="${label}"]`)!;

    field.value = value;
    field.dispatchEvent(new Event('input'));
    await settle();
  }

  async function loseLookUps(): Promise<void> {
    http
      .match((one) => one.url.endsWith('/outcome'))
      .filter((one) => !one.cancelled)
      .forEach((one) => one.error(new ProgressEvent('error')));
    await settle();
  }

  /** The request and the look-up after it both get no answer. */
  async function pressAndLose(name: string, url: string) {
    await press(name);

    const sent = http.expectOne(url);

    sent.error(new ProgressEvent('error'));
    await settle();
    await loseLookUps();

    return sent.request;
  }

  async function openChosen(): Promise<void> {
    await load(MODEL_URL);
    await answerAll();
    await goTo(DRAWER_URL);
    await press('+');
    await answerAll();
  }

  async function expectSameAdd(first: { body: unknown; headers: { get(name: string): unknown } }) {
    expect(document.body.textContent).toContain(NO_ANSWER);
    expect(document.querySelector<HTMLInputElement>('input[inputmode="numeric"]')!.value).toBe('2');

    await press('Add to plan');

    const again = http.expectOne(`${PRINT_AGAIN}/plan-item`);

    expect(again.request.headers.get('Idempotency-Key')).toBe(first.headers.get('Idempotency-Key'));
    expect(again.request.body).toEqual(first.body);

    again.flush({ project_id: 'x', run_ids: ['r'] });
    await settle();

    expect(document.body.textContent).toContain('Added to your planning list');
  }

  it('sends the same add after Close, another page and opening it again', async () => {
    await openChosen();

    const first = await pressAndLose('Add to plan', `${PRINT_AGAIN}/plan-item`);

    await press('Close');
    await settle();
    await goTo('/other/page');
    await goTo(MODEL_URL);
    await goTo(DRAWER_URL);
    await loseLookUps();
    await expectSameAdd(first);
  });

  it('sends the same add after the page was loaded again', async () => {
    await openChosen();

    const first = await pressAndLose('Add to plan', `${PRINT_AGAIN}/plan-item`);

    await press('Close');
    await load(MODEL_URL);
    await loseLookUps();
    await answerAll();
    await goTo(DRAWER_URL);
    await expectSameAdd(first);

    // Its outcome is known now, so the next drawer starts anew.
    await load(MODEL_URL);
    await answerAll();
    await goTo(DRAWER_URL);

    expect(document.body.textContent).not.toContain(NO_ANSWER);
    expect(button('Add to plan')).toBeDefined();
  });

  it('only looks up figures without an answer after the page was loaded again', async () => {
    await openChosen();
    await press('Enter estimate');
    await type('Grams of', '12');
    await answerAll();
    await press('Cancel');

    await pressAndLose('Save figures', `${PRINT_AGAIN}/figures`);
    await load(DRAWER_URL);
    await loseLookUps();
    await answerAll();

    expect(document.body.textContent).toContain(NO_ANSWER_FIGURES);

    await press('Add to plan');
    http.expectNone(`${PRINT_AGAIN}/plan-item`);
  });

  it('says beside the buttons that the figures have no answer', async () => {
    await openChosen();
    await press('Enter estimate');
    await type('Grams of', '12');
    await answerAll();
    await press('Cancel');
    await pressAndLose('Save figures', `${PRINT_AGAIN}/figures`);

    const buttons = document.querySelector('[data-surface-buttons]')!;

    expect(buttons.textContent).toContain(NO_ANSWER_FIGURES);
    expect(buttons.textContent).toContain('Check again');
  });

  function decisionAnswer(action: 'confirm' | 'use'): PrintAgain {
    const base = answerOf();
    const state = action === 'confirm' ? 'not_confirmed' : 'current';
    const figures: FigureSet = {
      asks_shape: false,
      channels: base.plates[0].lines,
      colour_change_waste: null,
      conflicts: [],
      duration_s: 3120,
      grams_include_waste: null,
      is_confirmed: false,
      more_file_ids: [],
      not_used: [],
      outcome_key: 'plate-basis',
      shape_not_checked: true,
      state_of_grams: state,
      summary: {
        estimate_id: 'e1',
        for_filaments: null,
        model_file_id: 'f1',
        origin: 'gcode',
        place: action === 'confirm' ? 'in_use' : 'beside',
        state,
        waits_for_revision_id: null,
      },
      total_grams: '12.50',
      verdict: {
        by_date: null,
        differences: [],
        has_project: false,
        missing_in_both: [],
        not_checked: [],
        not_compared: [],
        reason: null,
        shape_reading: 'read',
        state,
      },
    };
    return {
      ...base,
      plates: [{ ...base.plates[0], figures, state }],
      still_needed: action === 'use' ? [{ code: 'figures_not_in_use', plate_id: 'p1' }] : [],
      can_add: false,
    };
  }

  it.each([
    ['confirm', 'I sliced it as it is now', 'Estimate confirmed'],
    ['use', 'Use these figures', 'These figures are in use'],
  ] as const)(
    'recovers the %s request by its key after a reload',
    async (action, label, message) => {
      const url = `/api/v1/imports/figures/e1/${action}`;
      const answer = decisionAnswer(action);

      await load(DRAWER_URL);
      await answerAll(answer);
      const first = await pressAndLose(label, url);
      const key = first.headers.get('Idempotency-Key');

      await load(DRAWER_URL);
      const outcome = http.expectOne(`/api/v1/system/saves/${key}/outcome`);

      expect(document.body.textContent).toContain(NO_ANSWER_FIGURES);
      http.expectNone(url);
      outcome.flush({ state: 'done', result: null });
      await settle();
      await answerAll();

      expect(document.body.textContent).toContain(message);
      expect(document.body.textContent).not.toContain(NO_ANSWER_FIGURES);
    },
  );

  it.each(['done', 'closed'])(
    'reopens the draft after confirmation settles as %s',
    async (state) => {
      const answer = decisionAnswer('confirm');

      await load(MODEL_URL);
      await answerAll();
      await TestBed.inject(Router).navigateByUrl(DRAWER_URL);
      await answerAll(answer);
      await press('Enter estimate');
      await type('Grams of', '18');
      await answerAll(answer);

      const first = await pressAndLose(
        'I sliced it as it is now',
        '/api/v1/imports/figures/e1/confirm',
      );
      await press('Close');
      void TestBed.inject(PendingSaves).lookUpNow();
      const key = first.headers.get('Idempotency-Key');

      http.expectOne(`/api/v1/system/saves/${key}/outcome`).flush({ state });
      await settle();
      await press('Open again');
      expect(TestBed.inject(Router).url).toBe(DRAWER_URL);
      await answerAll();

      expect(document.querySelector<HTMLInputElement>('input[aria-label^="Grams of"]')?.value).toBe(
        '18',
      );
    },
  );

  it('blocks another choice from Details while a drawer decision for that plate is pending', async () => {
    await load(MODEL_URL);
    await answerAll();
    await TestBed.inject(Router).navigateByUrl(DRAWER_URL);
    await answerAll(decisionAnswer('use'));
    const first = await pressAndLose('Use these figures', '/api/v1/imports/figures/e1/use');

    await press('Close');
    await load(MODEL_URL);
    const memory = TestBed.inject(PrintMemory);

    memory.resumePlateDecision('m1', 'p1', () => undefined);
    memory.savePlateDecision('m1', 'p1', { action: 'use', estimateId: 'e2' }, () => undefined);
    http.expectNone('/api/v1/imports/figures/e2/use');
    expect(memory.isPlateSaving('p1')).toBe(true);

    const key = first.headers.get('Idempotency-Key');

    http.expectOne(`/api/v1/system/saves/${key}/outcome`).flush({ state: 'done' });
    await settle();
    expect(memory.isPlateSaving('p1')).toBe(false);
  });

  it('blocks a drawer choice for a plate with a pending decision from Details', async () => {
    await load(MODEL_URL);
    await answerAll();
    const memory = TestBed.inject(PrintMemory);

    memory.savePlateDecision('m1', 'p1', { action: 'use', estimateId: 'e2' }, () => undefined);
    http.expectOne('/api/v1/imports/figures/e2/use').error(new ProgressEvent('error'));
    await settle();
    await TestBed.inject(Router).navigateByUrl(DRAWER_URL);
    await answerAll(decisionAnswer('use'));

    const use = button('Use these figures');

    expect(use.getAttribute('aria-disabled')).toBe('true');
    await press('Use these figures');
    http.expectNone('/api/v1/imports/figures/e1/use');

    http.expectOne((request) => request.url.endsWith('/outcome')).flush({ state: 'done' });
    await settle();

    expect(use.hasAttribute('aria-disabled')).toBe(false);
  });

  it('reads the plates of the model page again once the figures are saved', async () => {
    await openChosen();
    await press('Enter estimate');
    await type('Grams of', '12');
    await answerAll();
    await press('Cancel');

    // More than one section of the page reads them.
    const readers = open(PLATES).length;

    expect(readers).toBeGreaterThan(0);

    await press('Save figures');
    http.expectOne(`${PRINT_AGAIN}/figures`).flush({ event_ids: ['e1'], plate_ids: ['p1'] });
    await settle();
    await answerAll();

    expect(open(PLATES)).toHaveLength(readers);
  });

  it('reads them again too when the look-up finds the figures after closing', async () => {
    await openChosen();
    await press('Enter estimate');
    await type('Grams of', '12');
    await answerAll();
    await press('Cancel');
    await pressAndLose('Save figures', `${PRINT_AGAIN}/figures`);
    await press('Close');
    await answerAll();

    const readers = open(PLATES).length;

    void TestBed.inject(PendingSaves).lookUpNow();
    http
      .expectOne((one) => one.url.endsWith('/outcome'))
      .flush({ state: 'done', result: { event_ids: ['e1'], plate_ids: ['p1'] } });
    await settle();
    await answerAll();

    expect(readers).toBeGreaterThan(0);
    expect(open(PLATES)).toHaveLength(readers);
  });

  it('brings the choices back when the add turns out not to be stored after a reload', async () => {
    await openChosen();

    const first = await pressAndLose('Add to plan', `${PRINT_AGAIN}/plan-item`);

    await load(MODEL_URL);
    http.expectOne((one) => one.url.endsWith('/outcome')).flush({ state: 'closed' });
    await settle();
    await answerAll();
    await goTo(DRAWER_URL);
    await answerAll();

    expect(document.body.textContent).toContain('Not added.');
    expect(document.querySelector<HTMLInputElement>('input[inputmode="numeric"]')!.value).toBe('2');

    await press('Add to plan');

    const again = http.expectOne(`${PRINT_AGAIN}/plan-item`);

    // The server has closed the old key for good.
    expect(again.request.headers.get('Idempotency-Key')).not.toBe(
      first.headers.get('Idempotency-Key'),
    );
  });
});
