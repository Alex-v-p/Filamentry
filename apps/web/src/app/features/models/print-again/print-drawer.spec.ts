import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { Component } from '@angular/core';
import { Router, provideRouter } from '@angular/router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { Surfaces } from '../../../shared/ui/surface';
import { openPrintAgain } from './open-print-again';
import { answerOf, lineOf } from './print-testing';
import type { Need, PrintAgain, PrintWish } from './print-types';

const URL = '/api/v1/catalogue/models/m1/print-again';

const CHANGED = 'This changed while you were typing. Check your figures.';

@Component({ template: '' })
class PlannerPage {}

/** The answer when the chosen spool has another colour or material than the plate. */
function askedAbout(kind: 'colour' | 'material', isApproved: boolean): PrintAgain {
  const plain = answerOf();
  const plate = plain.plates[0];
  const unknown = {
    ...plate,
    lines: plate.lines.map((line) => ({ ...line, grams: null, grams_from: null })),
    duration_s: null,
    duration_from: null,
  };

  return answerOf({
    plates: [isApproved ? unknown : plate],
    questions: [
      {
        plate_id: 'p1',
        channel: 1,
        kind,
        spool: { spool_id: 's2', label: 'White', code: null },
        from_material: 'PETG',
        from_colour: 'Black',
        to_material: kind === 'material' ? 'PLA' : 'PETG',
        to_colour: kind === 'material' ? 'Orange' : 'White',
        is_approved: isApproved,
        old_grams: '12.50',
      },
    ],
  });
}

describe('the drawer of Print again', () => {
  let http: HttpTestingController;

  beforeEach(() => {
    const planner = new Promise<typeof PlannerPage>((resolve) => {
      showPlanner = () => resolve(PlannerPage);
    });

    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([{ path: 'planner', loadComponent: () => planner }]),
      ],
    });
    http = TestBed.inject(HttpTestingController);
    router = TestBed.inject(Router);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    document.body.innerHTML = '';
  });

  let router: Router;

  let showPlanner: () => void;

  async function settle(): Promise<void> {
    TestBed.tick();
    await new Promise((resolve) => setTimeout(resolve));
    TestBed.tick();
  }

  function button(name: string): HTMLButtonElement {
    const all = [...document.querySelectorAll('button')];

    return all.find((one) => one.textContent!.trim() === name)!;
  }

  it('shows the answer and adds it once to the planning list', async () => {
    openPrintAgain(TestBed.inject(Surfaces), { modelId: 'm1', query: {} });
    await settle();
    http.expectOne(URL).flush(answerOf());
    await settle();
    // The lines of the answer are named once, so that the server offers spools for them.
    await new Promise((resolve) => setTimeout(resolve, 450));
    http.match(URL).forEach((one) => one.flush(answerOf()));
    await settle();

    expect(document.body.textContent).toContain('Enough');

    button('Add to plan').click();
    button('Add to plan').click();
    await settle();

    const request = http.expectOne(`${URL}/plan-item`);

    expect(request.request.body.basis).toBe('basis-1');
    expect(request.request.headers.get('Idempotency-Key')).toBeTruthy();

    request.flush({ project_id: 'x', run_ids: ['r'] });
    await settle();

    expect(document.body.textContent).toContain('Added to your planning list');
    expect(document.body.textContent).not.toMatch(/send to the printer|start printing/i);
  });

  /** Waits past the 400 ms after a change and answers what was asked; returns the last wish. */
  async function answerWith(answer: PrintAgain): Promise<PrintWish | null> {
    await new Promise((resolve) => setTimeout(resolve, 450));

    const asked = http.match(URL).filter((one) => !one.cancelled);

    asked.forEach((one) => one.flush(answer));
    await settle();

    return asked.at(-1)?.request.body ?? null;
  }

  async function open(answer: PrintAgain) {
    const ref = openPrintAgain(TestBed.inject(Surfaces), { modelId: 'm1', query: {} });

    await settle();
    http.expectOne(URL).flush(answer);
    await settle();
    await answerWith(answer);

    return ref;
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

  it('never sends what was typed for one filament as figures of another', async () => {
    await open(askedAbout('colour', false));
    await press('Use White');
    await answerWith(askedAbout('colour', true));
    await type('Grams of', '15.2');
    await type('Minutes', '54');
    await answerWith(askedAbout('colour', true));

    await press('Back to Black');

    const black = await answerWith(askedAbout('colour', false));

    expect(black!.lines!.filter((line) => line.is_typed)).toEqual([]);
    expect(black!.times).toEqual([]);

    await press('Use White');

    const white = await answerWith(askedAbout('colour', true));

    expect(white!.lines![0]).toMatchObject({ is_typed: true, grams: expect.stringMatching('15') });
    expect(white!.times).toEqual([{ plate_id: 'p1', duration_s: 3240 }]);
  });

  it('sends the same request again after a lost answer, so that one item is added', async () => {
    await open(answerOf());
    await press('Add to plan');

    const first = http.expectOne(`${URL}/plan-item`);
    const key = first.request.headers.get('Idempotency-Key');

    first.error(new ProgressEvent('error'));
    await settle();
    // Saving changed the figures, so another question would get another basis.
    document.dispatchEvent(new Event('visibilitychange'));
    await answerWith(answerOf({ basis: 'basis-2' }));

    await press('Add to plan');

    const second = http.expectOne(`${URL}/plan-item`);

    expect(second.request.headers.get('Idempotency-Key')).toBe(key);
    expect(second.request.body).toEqual(first.request.body);

    second.flush({ project_id: 'x', run_ids: ['r'] });
    await settle();

    expect(document.body.textContent).toContain('Added to your planning list');
  });

  /** Closes the drawer and opens it anew; an answer that is asked for is given. */
  async function reopen(ref: { close: () => void; closed: Promise<unknown> }) {
    ref.close();
    await ref.closed;
    openPrintAgain(TestBed.inject(Surfaces), { modelId: 'm1', query: {} });
    await settle();
    http.match(URL).forEach((one) => one.flush(answerOf({ basis: 'basis-2' })));
    await settle();
  }

  it('keeps the key of an unanswered add when the drawer is opened again', async () => {
    const ref = await open(answerOf());

    await press('Add to plan');

    const first = http.expectOne(`${URL}/plan-item`);

    first.error(new ProgressEvent('error'));
    await settle();
    await reopen(ref);

    expect(document.body.textContent).toContain('No answer. It may have worked.');

    await press('Add to plan');

    const second = http.expectOne(`${URL}/plan-item`);

    expect(second.request.headers.get('Idempotency-Key')).toBe(
      first.request.headers.get('Idempotency-Key'),
    );
    expect(second.request.body).toEqual(first.request.body);

    second.flush({ project_id: 'x', run_ids: ['r'] });
    await settle();

    expect(document.body.textContent).toContain('Added to your planning list');
  });

  it('stores figures with a lost answer no second time', async () => {
    const ref = await open(answerOf());

    await press('Enter estimate');
    await type('Grams of', '12');
    await answerWith(answerOf());
    await press('Cancel');
    await press('Save figures');

    const first = http.expectOne(`${URL}/figures`);

    first.error(new ProgressEvent('error'));
    await settle();

    expect(document.body.textContent).toContain('No answer about saving the figures');
    // Quick rule 4 explains the pending save on tap without sending either write again.
    await press('Add to plan');
    expect(document.body.textContent).toContain('Check whether the figures were saved.');

    await reopen(ref);

    expect(document.body.textContent).toContain('No answer about saving the figures');

    await press('Add to plan');
    await press('Close');

    http.expectNone(`${URL}/figures`);
    http.expectNone(`${URL}/plan-item`);

    openPrintAgain(TestBed.inject(Surfaces), { modelId: 'm1', query: {} });
    await settle();

    const key = first.request.headers.get('Idempotency-Key');
    const lookUps = http.match(`/api/v1/system/saves/${key}/outcome`);

    lookUps.at(-1)!.flush({ state: 'done', result: { event_ids: ['e1'], plate_ids: ['p1'] } });
    await settle();
    http.match(URL).forEach((one) => one.flush(answerOf()));
    await settle();

    expect(document.body.textContent).toContain('Estimate saved for revision b');
    expect(document.body.textContent).not.toContain('No answer about saving the figures');
  });

  for (const route of ['the answer to what was typed', 'the refresh']) {
    it(`saves nothing over figures that changed elsewhere, seen by ${route}`, async () => {
      const elsewhere = answerOf({ figures_basis: 'figures-2' });

      await open(answerOf());
      await press('Enter estimate');
      await type('Grams of', '12');

      if (route === 'the refresh') {
        await answerWith(answerOf());
        document.dispatchEvent(new Event('visibilitychange'));
      }

      await answerWith(elsewhere);

      expect(document.body.textContent).toContain(CHANGED);

      await press('Add to plan');
      http.expectNone(`${URL}/plan-item`);

      await press('Cancel');
      await press('Save figures');
      http.expectNone(`${URL}/figures`);

      await press('I checked them');
      await answerWith(elsewhere);
      await press('Cancel');
      await press('Save figures');

      expect(http.expectOne(`${URL}/figures`).request.body.figures_basis).toBe('figures-2');
    });
  }

  it('offers weighing before confirmation for a spool held by an ended print', async () => {
    const line = lineOf({ verdict: 'in_use' });
    const [spool] = line.spools;
    line.spools = [
      { ...spool, used_by: { attempt_id: 'print-1', end: 'ended', name: 'Test clip' } },
    ];

    await open(answerOf({ lines: [line], can_add: false }));

    const actions = [...document.querySelectorAll('button')]
      .map((item) => item.textContent?.trim())
      .filter((label) => label === 'Weigh Black A' || label === 'Confirm print');

    expect(actions).toEqual(['Weigh Black A', 'Confirm print']);
  });

  it('only navigates to the planner, and closes once the page is there', async () => {
    const ref = await open(answerOf());
    const closed = vi.fn();

    await press('Add to plan');
    http.expectOne(`${URL}/plan-item`).flush({ project_id: 'x', run_ids: ['r'] });
    await settle();
    ref.beforeClosed(closed);

    const openPlan = [...document.querySelectorAll('a')].find(
      (link) => link.textContent?.trim() === 'Open plan',
    );

    expect(openPlan?.getAttribute('href')).toBe('/planner');
    openPlan!.click();
    await settle();

    // Closing steps back in the history, which would cancel the way to the planner.
    expect(document.body.textContent).toContain('Added to your planning list');
    expect(closed).not.toHaveBeenCalled();

    showPlanner();
    await settle();
    await settle();

    expect(router.url).toBe('/planner');
    await vi.waitFor(() => expect(closed).toHaveBeenCalled());
  });

  it('names the plates of the start times, counted over the ticked ones', async () => {
    const [plate] = answerOf().plates;
    const plates = [1, 2, 3].map((number) => ({
      ...plate,
      plate_id: `p${number}`,
      name: `Plate ${number}`,
      is_ticked: number !== 2,
    }));
    const at = '2026-01-05T10:00:00Z';
    const prints = [0, 1].map((place) => ({
      copy: 1,
      plate: place,
      start_at: at,
      ends_at: at,
      take_off_at: null,
    }));

    await open(answerOf({ plates, times: { prints, limited: null } as PrintAgain['times'] }));

    expect(document.body.textContent).toContain('Copy 1, Plate 1:');
    expect(document.body.textContent).toContain('Copy 1, Plate 3:');
  });

  it('puts the missing-time reason and shortcut beside Add to plan', async () => {
    const plate = { ...answerOf().plates[0], duration_s: null, duration_from: null };

    await open(
      answerOf({
        plates: [plate],
        can_add: false,
        still_needed: [{ code: 'print_time', plate_id: plate.plate_id } as Need],
      }),
    );

    const add = button('Add to plan');
    const footer = add.closest('[data-surface-buttons]')!;
    const reason = footer.querySelector('#print-add-reason');

    const quietCopy = [...document.querySelectorAll('fieldset p.s.m')].map((p) =>
      p.textContent?.trim(),
    );

    expect(quietCopy).toContain('Print time unknown');

    // Quick rule 4. A missing time is explained on submission and opens the hours field.
    expect(add.disabled).toBe(false);
    expect(add.hasAttribute('aria-disabled')).toBe(false);
    expect(add.getAttribute('aria-describedby')).toBe('print-add-reason');
    add.click();
    await settle();
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Hours, Plate 1');
    http.expectNone(`${URL}/plan-item`);
    expect(button('Add to queue')).toBeTruthy();
    expect(add.getAttribute('aria-describedby')).toBe('print-add-reason');
    expect(reason?.textContent).toContain('Add a print time to continue.');
    const shortcut = [...footer.querySelectorAll('button')].find(
      (control) => control.textContent?.trim() === 'Add print time',
    )!;
    shortcut.click();
    await settle();

    expect(document.activeElement?.getAttribute('aria-label')).toBe('Hours, Plate 1');
    expect(
      document.querySelector<HTMLInputElement>('input[aria-label="Hours, Plate 1"]')?.value,
    ).toBe('');
    http.expectNone(`${URL}/plan-item`);
  });

  it('offers no fields for another material, and says where the sliced file goes', async () => {
    await open(askedAbout('material', false));
    await press('Use Orange');
    await answerWith(askedAbout('material', true));

    expect(document.querySelector('input[aria-label^="Grams of"]')).toBeNull();
    expect(button('Enter estimate')).toBeUndefined();
    expect(document.body.textContent).toContain('Add the sliced file on the model page');
  });
});
