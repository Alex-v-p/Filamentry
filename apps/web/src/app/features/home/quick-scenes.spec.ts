import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { makeQuickFixtures } from '../../core/api/quick-fixtures';
import { QuickUploads } from '../../core/uploads/quick-uploads';
import {
  DRAFT_FORM,
  PRINT,
  effect,
  setUpResultForm,
  settle,
} from '../../shared/prints/result-form/result-form-testing';
import { FakeSurfaces } from '../../shared/ui/forms/fake-surfaces';
import { LibraryStart } from './library-start';

const log = '/api/v1/printer/attempts';
const forecast = '/api/v1/planner/queue/forecast';
const data = makeQuickFixtures();
const run = data.forecast.next_run_id;
const record = '/api/v1/planner/runs/' + run + '/record';
const draft = { ...data.estimate, said: 'by_hand', attempt_id: null, version: null };
const started = {
  ...data.print,
  id: 'print',
  state: 'running',
  end: 'running',
  version: 3,
  owner_result: null,
  confirmed_at: null,
  planned_run_id: run,
  usage_confirmed: false,
  settlement_complete: false,
  usage_lines: [],
  settlement_number: null,
  undo_id: 'started',
};

setUpResultForm();

async function library(pending = false, assigned = true) {
  TestBed.overrideProvider(QuickUploads, { useValue: { drops: () => [] } });
  const surfaces = TestBed.inject(FakeSurfaces);
  surfaces.isPhone.set(true);
  const fixture = TestBed.createComponent(LibraryStart);
  const page: HTMLElement = fixture.nativeElement;
  const http = TestBed.inject(HttpTestingController);
  await settle();
  http.expectOne('/api/v1/printer/page').flush(
    pending
      ? {
          ...data.home.printer,
          next_in_plan: {
            planned_run_id: run,
            plate_id: 'clip-plate',
            name: 'Clip',
            lines: assigned ? [{ channel: 2, spool_id: 'a', spool_label: 'Black A' }] : [],
          },
        }
      : data.home.printer,
  );
  http.expectOne((r) => r.url === '/api/v1/alerts').flush({ items: [] });
  http.expectOne(forecast).flush({
    ...data.forecast,
    rows: [{ ...data.forecast.rows[0], plate_id: 'clip-plate' }, ...data.forecast.rows.slice(1)],
  });
  await settle();
  const shown = http.expectOne(DRAFT_FORM);
  expect(shown.request.body.planned_run_id).toBe(run);
  if (!pending) shown.flush(draft);
  await settle();
  const taps: string[] = [];
  async function tap(label: string, root = page) {
    const button = [...root.querySelectorAll('button')].find(
      (b) => b.textContent?.trim() === label,
    )!;
    taps.push(label);
    button.click();
    await settle();
  }
  async function preview(url: string) {
    const pending = http.match(url).filter((r) => !r.cancelled);
    expect(pending.length).toBeGreaterThan(0);
    for (const request of pending) request.flush(effect());
    await settle();
  }
  return { page, http, tap, taps, surfaces, preview };
}

it('scene 1 logs a print with the result open in two taps while monitoring is stale', async () => {
  const { page, http, tap, taps, surfaces, preview } = await library();
  expect(page.textContent).toContain('Status unknown · last seen 14:09');
  await tap('Log a print');
  http.expectOne(DRAFT_FORM).flush(data.unknown);
  await settle();
  await tap('Save with result open', surfaces.current!.element);
  await preview(log + '/preview');
  const write = http.expectOne(log);
  expect(write.request.body).toMatchObject({
    name: null,
    model_id: null,
    result: 'unknown',
    contents: [],
    lines: [{ spool_id: null, grams: null }],
  });
  expect(taps).toHaveLength(2);
  expect(http.match((r) => r.method !== 'GET' && !r.url.endsWith('/preview'))).toHaveLength(0);
});

it('scene 2 records Started then Done for the same four-piece copy in two taps', async () => {
  const { http, tap, taps, preview, page } = await library();
  expect(page.textContent).toContain('≈24 g');
  await tap('Started');
  http.expectOne(DRAFT_FORM).flush(draft);
  await settle();
  await preview(log + '/preview');
  const start = http.expectOne(record);
  expect(start.request.body).toMatchObject({ action: 'started', lines: [{ grams: null }] });
  start.flush(started);
  await settle();
  http.expectOne(PRINT).flush(started);
  await settle();
  http.expectOne(PRINT + '/form').flush({ ...draft, attempt_id: 'print', version: 3 });
  await settle();
  const active = page.querySelector('app-quick-print-actions')!;
  expect(active.textContent).toContain('4 good pieces');
  expect(active.textContent).toContain('≈24 g');
  expect(active.textContent).toContain('Failed · grams unknown');
  await tap('Done');
  http.expectOne(PRINT).flush(started);
  http.expectOne(PRINT + '/form').flush({ ...draft, attempt_id: 'print', version: 3 });
  await settle();
  await preview(PRINT + '/confirm/preview');
  const done = http.expectOne(record);
  expect(done.request.body).toMatchObject({
    action: 'good',
    attempt_id: 'print',
    version: 3,
    lines: [{ grams: '24.00', provenance: 'slicer' }],
    contents: [{ good: 4, failed: 0 }],
  });
  expect(taps).toEqual(['Started', 'Done']);
  expect(http.match(record)).toHaveLength(0);
});

it('scene 4 records one failure in one tap without accepting the 24 g estimate', async () => {
  const { http, tap, taps, preview } = await library();
  await tap('Failed');
  http.expectOne(DRAFT_FORM).flush(draft);
  await settle();
  await preview(log + '/preview');
  const write = http.expectOne(record);
  expect(write.request.body).toMatchObject({ action: 'failed', lines: [{ grams: null }] });
  expect(write.request.body.contents.every((part: { good: number }) => !part.good)).toBe(true);
  expect(taps).toHaveLength(1);
  http.expectNone(log);
});

it('gives Next a full row above the three actions at phone width', async () => {
  const { page } = await library();
  const next = page.querySelector('[aria-label="Next"]')!;
  expect(next.querySelector('h2')?.textContent).toContain('Next');
  expect(next.classList.contains('col')).toBe(true);
  expect(next.querySelectorAll('.grid button')).toHaveLength(3);
  expect(
    next.querySelector('h2')?.parentElement?.querySelector('button')?.textContent?.trim(),
  ).toBe('Change');
});

it('starts exactly what Next showed when the suggested spool changes in one tap', async () => {
  const { http, page, tap, taps, preview } = await library();
  const [line] = draft.lines;
  const shown = line.spool!;
  await tap('Started');
  http.expectOne(DRAFT_FORM).flush({
    ...draft,
    basis: 'different',
    lines: [{ ...line, spool: { ...shown, spool_id: 'new', label: 'Black B' } }],
  });
  await settle();
  await preview(log + '/preview');
  const first = http.expectOne(record);
  expect(first.request.body.lines[0]).toMatchObject({ spool_id: shown.spool_id, grams: null });
  first.flush(started);
  await settle();
  expect(taps).toEqual(['Started']);
  expect(page.textContent).toContain(
    'Started with ' + shown.label + '. The plan now shows Black B.',
  );
});

it('names the new estimate after a single Started tap without charging it', async () => {
  const { http, page, tap, taps, preview } = await library();
  await tap('Started');
  http.expectOne(DRAFT_FORM).flush({
    ...draft,
    basis: 'estimate-edited',
    lines: [{ ...draft.lines[0], estimate_g: '30.000' }],
  });
  await settle();
  await preview(log + '/preview');
  const first = http.expectOne(record);
  expect(first.request.body.lines[0].grams).toBeNull();
  first.flush(started);
  await settle();
  expect(taps).toEqual(['Started']);
  expect(page.textContent).toContain('Started as shown. The estimate changed from 24 g to 30 g.');
});

it('one tap starts the named spool and channel before the detailed draft arrives', async () => {
  const { http, page, tap, taps, preview } = await library(true);
  expect(page.textContent).toContain('Black A');
  await tap('Started');
  const [line] = draft.lines;
  http.expectOne(DRAFT_FORM).flush({
    ...draft,
    lines: [{ ...line, channel: 3, spool: { ...line.spool, spool_id: 'b', label: 'Black B' } }],
  });
  await settle();
  await preview(log + '/preview');
  const save = http.expectOne(record);
  expect(save.request.body.lines).toMatchObject([{ spool_id: 'a', channel: 2, grams: null }]);
  save.flush(started);
  await settle();
  expect(taps).toEqual(['Started']);
  expect(page.textContent).toContain('Started with Black A. The plan now shows Black B.');
});

it('does not silently assign a new spool on a one-tap start shown as unknown', async () => {
  const { http, page, tap, taps, preview } = await library(true, false);
  expect(page.textContent).toContain('Spool unknown');
  await tap('Started');
  http.expectOne(DRAFT_FORM).flush(draft);
  await settle();
  await preview(log + '/preview');
  const save = http.expectOne(record);
  expect(save.request.body.lines).toMatchObject([{ spool_id: null, channel: null, grams: null }]);
  save.flush(started);
  await settle();
  expect(taps).toEqual(['Started']);
  expect(page.textContent).toContain('Started with Unknown spool.');
});

it('keeps both unassigned colours when Started precedes the draft', async () => {
  const { http, tap, taps, preview } = await library(true, false);
  await tap('Started');
  http
    .expectOne(DRAFT_FORM)
    .flush({ ...draft, lines: [1, 2].map((channel) => ({ ...draft.lines[0], channel })) });
  await settle();
  await preview(log + '/preview');
  const save = http.expectOne(record);
  expect(save.request.body.lines).toMatchObject(
    [1, 2].map((channel) => ({ spool_id: null, channel, grams: null })),
  );
  save.flush(started);
  await settle();
  expect(taps).toEqual(['Started']);
});
