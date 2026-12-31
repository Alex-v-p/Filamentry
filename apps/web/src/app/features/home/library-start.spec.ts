import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import type { HomeReads } from '../../core/api/quick-contracts';
import { makeQuickFixtures } from '../../core/api/quick-fixtures';
import { PrintResultForms } from '../../shared/prints/result-form/print-result-forms';
import { Surfaces } from '../../shared/ui/surface';
import { AddSpoolDrawer } from '../filament/add/add-spool-drawer';
import { WeighDrawer } from '../filament/weigh/weigh-drawer';
import { QuickUploads } from '../../core/uploads/quick-uploads';
import { LibraryStart } from './library-start';

const PRINTER = '/api/v1/printer/page';
const ALERTS = '/api/v1/alerts';
const FORECAST = '/api/v1/planner/queue/forecast';
const WEIGH = '/api/v1/filament/weigh/next';
const STOCK = '/api/v1/filament';
const DATA = makeQuickFixtures().home;

async function show() {
  const forms = { open: vi.fn().mockResolvedValue({ kind: 'cancelled' }), commit: vi.fn() };
  const upload = { add: vi.fn(), drops: () => [] };
  const surfaces = { open: vi.fn(() => ({ closed: Promise.resolve() })) };
  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(),
      provideHttpClientTesting(),
      provideRouter([]),
      { provide: PrintResultForms, useValue: forms },
      { provide: QuickUploads, useValue: upload },
      { provide: Surfaces, useValue: surfaces },
    ],
  });
  const fixture = TestBed.createComponent(LibraryStart);
  fixture.detectChanges();
  await fixture.whenStable();

  const page = fixture.nativeElement as HTMLElement;
  const http = TestBed.inject(HttpTestingController);
  const button = (words: string) =>
    [...page.querySelectorAll('button')].find((one) => one.textContent?.trim() === words)!;

  return { fixture, page, http, forms, upload, surfaces, button };
}

describe('the Library start section', () => {
  it('keeps both active prints visible when another result and alert are waiting', async () => {
    const { fixture, http, page } = await show();
    const print = { ...makeQuickFixtures().print, origin: 'manual', state: 'running', version: 3 };
    http.expectOne(PRINTER).flush({
      ...DATA.printer,
      active_manual: [
        { ...print, label: 'Running clip' },
        { ...print, id: 'second', label: 'Running cover' },
      ],
    });
    http
      .expectOne((request) => request.url === ALERTS)
      .flush({ items: [{ id: 'one', title: 'Review stock' }] });
    fixture.detectChanges();
    expect(page.textContent).toContain('Running clip');
    expect(page.textContent).toContain('Running cover');
    expect(page.textContent).toContain('Review stock');
  });

  it('shows the printer warning even when a folder alert was newer', async () => {
    const { fixture, http, page } = await show();
    http.expectOne(PRINTER).flush(DATA.printer);
    http
      .expectOne((request) => request.url === ALERTS)
      .flush({
        items: [
          { id: 'one', title: 'Folder unavailable', kind: 'folders', severity: 'warning' },
          { id: 'two', title: 'Printer paused', kind: 'needs_attention', severity: 'warning' },
        ],
      });
    fixture.detectChanges();
    expect(page.textContent).toContain('Printer paused');
    expect(page.textContent).not.toContain('Folder unavailable');
  });

  it('opens the shared log in one tap while the printer answer is blocked', async () => {
    const { button, forms, http } = await show();

    const log = button('Log a print');
    log.click();

    expect(http.expectOne(PRINTER).request.method).toBe('GET');
    expect(forms.open).toHaveBeenCalledExactlyOnceWith({ use: 'log' }, log);
    expect(http.match((request) => request.method !== 'GET')).toEqual([]);
  });

  it('opens the picker in one tap and adds files to the shared queue', async () => {
    const { page, button, upload } = await show();
    const picker = page.querySelector<HTMLInputElement>('input[type=file]')!;
    const file = new File(['solid'], 'clip.stl');
    const activate = vi.spyOn(picker, 'click');

    button('Add files').click();
    expect(activate).toHaveBeenCalledTimes(1);

    Object.defineProperty(picker, 'files', { value: [file] });
    picker.dispatchEvent(new Event('change'));
    expect(upload.add).toHaveBeenCalledExactlyOnceWith([file]);
  });

  it('binds Done to the displayed draft and the chosen spool even if its label is reused', async () => {
    const { button, fixture, forms, http, page } = await show();
    forms.commit.mockResolvedValue({ kind: 'later' });
    http.expectOne(FORECAST).flush(DATA.forecast);
    fixture.detectChanges();
    await fixture.whenStable();
    const draft = http.expectOne('/api/v1/printer/attempts/draft-form');
    expect(draft.request.body.planned_run_id).toBe(DATA.forecast.next_run_id);
    draft.flush({
      basis: 'shown',
      parts: [{ copies: 4 }],
      lines: [{ spool: { spool_id: 'b', label: 'Black B' }, estimate_g: '24' }],
    });
    fixture.detectChanges();
    expect(page.textContent).toContain('Black B');
    expect(page.textContent).toContain('4 good');
    button('Done').click();
    expect(forms.commit.mock.calls[0][0]).toMatchObject({
      basis: 'shown',
      displayed: { ids: ['b'], spools: ['Black B'], pieces: 4 },
    });
  });

  it('shows the next estimate in zero taps and records the start in one', async () => {
    const { button, fixture, forms, http, page } = await show();
    forms.commit.mockResolvedValue({ kind: 'later' });
    expect(
      page.querySelector('[aria-label="Loading next plate"]')?.classList.contains('h-40'),
    ).toBe(true);
    http.expectOne(FORECAST).flush(DATA.forecast);
    fixture.detectChanges();

    expect(page.textContent).toContain('≈24 g');
    expect(page.textContent).toContain('≈20 min');
    expect(page.textContent).not.toContain('29 g');

    const start = button('Started');
    start.click();
    expect(forms.commit).toHaveBeenCalledExactlyOnceWith(
      {
        use: 'log',
        displayed: { spools: [], grams: DATA.forecast.rows[0].estimate_g },
        about: { plannedRunId: DATA.forecast.next_run_id },
      },
      'started',
      start,
    );
  });

  it.each([
    ['Done', 'good'],
    ['Failed', 'failed'],
  ] as const)('records %s for the next plate in one tap', async (label, action) => {
    const { button, fixture, forms, http } = await show();
    forms.commit.mockResolvedValue({ kind: 'later' });
    http.expectOne(FORECAST).flush(DATA.forecast);
    fixture.detectChanges();

    const record = button(label);
    record.click();

    expect(forms.commit).toHaveBeenCalledExactlyOnceWith(
      {
        use: 'log',
        displayed: { spools: [], grams: DATA.forecast.rows[0].estimate_g },
        about: { plannedRunId: DATA.forecast.next_run_id },
      },
      action,
      record,
    );
  });

  it('hands off Started and Done in two taps even when an alert arrives', async () => {
    const { button, fixture, forms, http, page } = await show();
    const print = { ...makeQuickFixtures().print, version: 1 };
    const runId = DATA.forecast.next_run_id;
    const active = { ...print, planned_run_id: runId, state: 'running', owner_result: null };
    forms.commit.mockResolvedValueOnce({
      kind: 'saved',
      printId: print.id,
      stillOpen: true,
      undoEventId: 'undo-start',
      undo: { kind: 'printer', id: 'undo-start' },
    });
    forms.commit.mockResolvedValueOnce({ kind: 'later' });
    http.expectOne((request) => request.url === ALERTS).flush({ items: [] });
    http.expectOne(FORECAST).flush(DATA.forecast);
    fixture.detectChanges();

    button('Started').click();
    await fixture.whenStable();
    http.expectOne(`/api/v1/printer/attempts/${print.id}`).flush(active);
    fixture.detectChanges();

    const done = button('Done');
    done.focus();
    http
      .expectOne((request) => request.url === ALERTS)
      .flush({
        items: [{ id: 'check-camera', title: 'Check the print', is_demo: false }],
      });
    fixture.detectChanges();

    expect(page.textContent).toContain('Check the print');
    expect(button('Done')).toBe(done);
    expect(button('Failed')).toBeDefined();
    expect(document.activeElement).toBe(done);
    done.click();

    expect(forms.commit).toHaveBeenCalledTimes(2);
    expect(forms.commit).toHaveBeenLastCalledWith(
      { use: 'confirm', printId: print.id, version: 1 },
      'good',
      done,
    );
    expect(button('Undo')).toBeDefined();
  });

  it('keeps Undo for a different saved print off the running card', async () => {
    const { button, fixture, forms, http, page } = await show();
    const print = makeQuickFixtures().print;
    const running = { ...print, id: 'running-print', state: 'running', owner_result: null };
    http.expectOne(PRINTER).flush({
      ...DATA.printer,
      state: 'no_printer',
      needs_you_print: running,
    });
    fixture.detectChanges();

    forms.open.mockResolvedValueOnce({
      kind: 'saved',
      printId: print.id,
      stillOpen: false,
      undoEventId: 'undo-receipt',
      undo: { kind: 'printer', id: 'undo-receipt' },
    });
    button('Log a print').click();
    await fixture.whenStable();
    http.expectOne(`/api/v1/printer/attempts/${print.id}`).flush(print);
    fixture.detectChanges();

    expect(button('Done')).toBeDefined();
    const undos = [...page.querySelectorAll('button')].filter(
      (one) => one.textContent?.trim() === 'Undo',
    );
    expect(undos).toHaveLength(1);
    expect(undos[0].closest('article')?.textContent).toContain('Saved as good');
  });

  it('shows status unknown with the last seen time and checks again in one tap', async () => {
    const { button, fixture, http, page } = await show();
    http.expectOne(PRINTER).flush(DATA.printer);
    fixture.detectChanges();

    expect(page.textContent).toContain('Status unknown · last seen 14:09');
    expect(page.textContent).not.toContain('%');

    button('Check again').click();
    http.expectOne(PRINTER);
  });

  it('opens suggested weighing in one tap with no configured printer', async () => {
    const { button, fixture, http, page, surfaces } = await show();
    const suggestion = {
      spool: {
        id: 'black-a',
        label: 'Black A',
        code: 'B-01',
        material: 'PLA',
        colour_name: 'Black',
        colour_hex: '#111111',
        derived_colour_name: null,
        is_demo: false,
      },
    } satisfies HomeReads['weigh'];
    http.expectOne(PRINTER).flush({ ...DATA.printer, state: 'no_printer' });
    http.expectOne(WEIGH).flush(suggestion);
    fixture.detectChanges();

    button('Weigh').click();
    expect(surfaces.open).toHaveBeenCalledExactlyOnceWith(
      WeighDrawer,
      expect.objectContaining({ data: { spoolId: suggestion.spool.id } }),
    );
    expect(button('Log a print')).toBeDefined();
    expect(page.textContent).not.toContain('Set up');
  });

  it('opens Add a spool in one tap when the inventory is empty', async () => {
    const { button, fixture, http, surfaces } = await show();

    http.expectOne(WEIGH).flush({ spool: null });
    fixture.detectChanges();
    await fixture.whenStable();
    http.expectOne(STOCK).flush({ spools_in_use: 0 });
    fixture.detectChanges();

    button('Add a spool').click();
    expect(surfaces.open).toHaveBeenCalledExactlyOnceWith(
      AddSpoolDrawer,
      expect.objectContaining({ data: { name: '' } }),
    );
  });

  it('refreshes independent reads on resume without a planning write', async () => {
    const { http } = await show();
    const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden');

    try {
      http.expectOne(PRINTER).flush(DATA.printer);
      http.expectOne(FORECAST).flush(DATA.forecast);
      http.expectOne(WEIGH).flush(DATA.weigh);
      document.dispatchEvent(new Event('visibilitychange'));

      http.expectNone(PRINTER);
      visibility.mockReturnValue('visible');
      document.dispatchEvent(new Event('visibilitychange'));

      http.expectOne(PRINTER);
      http.expectOne(FORECAST);
      http.expectOne(WEIGH);
      http.expectNone((request) => request.method !== 'GET');
    } finally {
      visibility.mockRestore();
    }
  });

  it('shows a live percentage and hides it after a failed refresh', async () => {
    const { button, fixture, http, page } = await show();
    http.expectOne(PRINTER).flush({
      ...DATA.printer,
      state: 'printing',
      progress_pct: 63,
    });
    fixture.detectChanges();

    expect(page.textContent).toContain('Printing · 63%');

    const visibility = vi.spyOn(document, 'visibilityState', 'get');

    try {
      visibility.mockReturnValue('hidden');
      document.dispatchEvent(new Event('visibilitychange'));
      visibility.mockReturnValue('visible');
      document.dispatchEvent(new Event('visibilitychange'));
      http.expectOne(PRINTER).flush(null, { status: 503, statusText: 'Unavailable' });
      fixture.detectChanges();

      expect(button('Check again')).toBeDefined();
      expect(page.textContent).toContain('Status unknown · last seen 14:09');
      expect(page.textContent).not.toContain('63%');
    } finally {
      visibility.mockRestore();
    }
  });

  it('opens the ended attempt in one tap while its result facts load', async () => {
    const { button, fixture, forms, http, page } = await show();
    const print = { ...makeQuickFixtures().print, owner_result: null };
    http.expectOne(PRINTER).flush({ ...DATA.printer, state: 'finished', headline: print });
    fixture.detectChanges();

    expect(page.textContent).toContain('Print finished');
    const log = button('Confirm print');
    log.focus();
    log.click();

    expect(forms.open).toHaveBeenCalledExactlyOnceWith({ use: 'confirm', printId: print.id }, log);
    expect(document.activeElement).toBe(log);
  });
});
