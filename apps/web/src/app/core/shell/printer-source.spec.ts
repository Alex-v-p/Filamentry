import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { currentPrinterStatus } from './current-printer-status';
import { choosePrinter } from './printer-snapshot';

const PRINTERS = '/api/v1/printer/printers';

const ATTEMPTS = '/api/v1/printer/attempts';

const ALERTS = '/api/v1/alerts';

/** The recording's clock, far from the device's. */
const PRINTER_NOW = '2026-01-15T18:40:00Z';

function printer(changes: Record<string, unknown> = {}) {
  return {
    id: 'bench',
    simulated: true,
    configured: true,
    monitoring_paused: false,
    now: PRINTER_NOW,
    capabilities: { telemetry: 'supported', progress: 'supported' },
    status: { state: 'fresh', value: 'idle', observed_at: PRINTER_NOW },
    job_label: null,
    progress_pct: { state: 'unknown', value: null },
    remaining_s: { state: 'unknown', value: null },
    printer_eta_at: null,
    ...changes,
  };
}

/** A failure that was found out after a gap in the contact. */
function attempt(changes: Record<string, unknown> = {}) {
  return {
    id: 'a1',
    origin: 'observed',
    state: 'failed',
    label: 'Test clip',
    ended_after: '2026-01-15T17:00:00Z',
    ended_by: '2026-01-15T17:36:00Z',
    ...changes,
  };
}

const page = (items: unknown[]) => ({ items, total: items.length, limit: 50, offset: 0 });

@Component({ template: '' })
class Watcher {
  readonly status = currentPrinterStatus();
}

describe('the printer status from the API', () => {
  afterEach(() => vi.useRealTimers());

  function setup() {
    vi.useFakeTimers();
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });

    const fixture = TestBed.createComponent(Watcher);
    const http = TestBed.inject(HttpTestingController);

    TestBed.tick();

    const expect1 = (url: string) => http.expectOne((request) => request.url === url);
    const lines = () => {
      const { title, detail } = fixture.componentInstance.status();

      return [title, detail];
    };

    return { http, expect1, lines };
  }

  it('is loading until the first answer, and only an empty list means no printer', () => {
    const { expect1, lines } = setup();

    expect(lines()).toEqual(['Loading', 'one moment']);

    expect1(PRINTERS).flush(page([]));

    expect(lines()[0]).toBe('No printer connected');
  });

  it('says unknown, not that there is none, when the first read fails', () => {
    const { expect1, lines } = setup();

    expect1(PRINTERS).flush({}, { status: 500, statusText: 'test' });
    TestBed.tick();

    expect(lines()).toEqual(['Status unknown', null]);
  });

  it('counts ages on the printer’s clock and goes stale without new answers', async () => {
    const { expect1, lines } = setup();

    expect1(PRINTERS).flush(page([printer()]));
    expect1(ATTEMPTS).flush(page([]));

    expect(lines()).toEqual(['Idle', null]);

    await vi.advanceTimersByTimeAsync(31_000);

    expect(lines()).toEqual(['Status unknown', 'last seen 19:40']);
  });

  it('never calls a status that isn’t fresh idle', () => {
    const { expect1, lines } = setup();
    const status = { state: 'stale', value: 'idle', observed_at: PRINTER_NOW };

    expect1(PRINTERS).flush(page([printer({ status })]));
    expect1(ATTEMPTS).flush(page([]));

    expect(lines()[0]).toBe('Status unknown');
  });

  it('keeps a failure up until its alert is handled, saying before for an unseen end', () => {
    const { expect1, lines } = setup();

    expect1(PRINTERS).flush(page([printer()]));
    expect1(ATTEMPTS).flush(page([attempt()]));

    const request = expect1(ALERTS);

    // Asking for the kind gets the alert also while that kind is muted.
    expect(request.request.params.getAll('kind')).toEqual(['printer_failure']);

    request.flush(page([{ category: 'printer_failure', is_new: true }]));

    expect(lines()).toEqual(['Print failed', 'before 18:36']);
  });

  it.each([
    ['its alert was handled', [{ category: 'printer_failure', is_new: false }]],
    ['the printer never reported it, so there is no alert', []],
  ])('lets a failure go once %s', (_, alerts) => {
    const { expect1, lines } = setup();

    expect1(PRINTERS).flush(page([printer()]));
    expect1(ATTEMPTS).flush(page([attempt()]));
    expect1(ALERTS).flush(page(alerts));

    expect(lines()).toEqual(['Idle', 'last print ended before 18:36']);
  });

  it('ignores an end that lies after the printer’s own now', () => {
    const { expect1, lines } = setup();
    const loggedToday = attempt({
      id: 'a2',
      origin: 'manual',
      state: 'succeeded',
      ended_after: '2026-12-23T10:00:00Z',
      ended_by: '2026-12-23T10:00:00Z',
    });

    expect1(PRINTERS).flush(page([printer()]));
    expect1(ATTEMPTS).flush(page([loggedToday, attempt()]));
    expect1(ALERTS).flush(page([{ category: 'printer_failure', is_new: true }]));

    expect(lines()).toEqual(['Print failed', 'before 18:36']);
  });

  it('asks again soon enough that a status never turns stale between answers', async () => {
    const { expect1 } = setup();

    expect1(PRINTERS).flush(page([]));
    await vi.advanceTimersByTimeAsync(5_000);

    expect1(PRINTERS).flush(page([]));
  });

  it('says there is no printer once none is set up, though the old ones stay listed', () => {
    const { expect1, lines } = setup();

    expect1(PRINTERS).flush(page([printer({ configured: false, monitoring_paused: true })]));

    expect(lines()[0]).toBe('No printer connected');
  });

  it('asks nothing while the tab is hidden', async () => {
    const { http, expect1 } = setup();

    expect1(PRINTERS).flush(page([]));
    vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden');
    document.dispatchEvent(new Event('visibilitychange'));
    await vi.advanceTimersByTimeAsync(60_000);

    http.expectNone(PRINTERS);
    vi.restoreAllMocks();
  });

  it('speaks about the set up printer that can tell the most, a real one first', () => {
    const basic = printer({ id: 'basic', capabilities: { telemetry: 'supported' } });
    const gone = printer({ id: 'gone', configured: false, simulated: false });
    const own = printer({ id: 'own', simulated: false });
    const chosen = (...printers: unknown[]) =>
      choosePrinter(printers as Parameters<typeof choosePrinter>[0])?.id;

    expect(chosen(basic, gone, printer())).toBe('bench');
    expect(chosen(printer(), own)).toBe('own');
    expect(chosen(gone)).toBeUndefined();
    expect(chosen()).toBeUndefined();
  });
});
