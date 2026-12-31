import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { currentPrinterStatus } from './current-printer-status';

const STATUS = '/api/v1/printer/status';

/** The recording's clock, far from the device's. */
const PRINTER_NOW = '2026-01-15T18:40:00Z';

function headerStatus(changes: Record<string, unknown> = {}) {
  return {
    printer_id: 'bench',
    is_demo: true,
    now: PRINTER_NOW,
    watching_paused: false,
    watching_paused_until: null,
    last_status_at: PRINTER_NOW,
    is_outdated: false,
    has_free_connection: true,
    state: 'idle',
    progress_pct: null,
    finish_at: null,
    print_name: null,
    last_print: null,
    ...changes,
  };
}

/** A failure that was found out after a gap in the contact. */
const failure = {
  result: 'failed',
  name: 'Test clip',
  end_seen: false,
  last_printing_at: '2026-01-15T17:00:00Z',
  first_after_at: '2026-01-15T17:36:00Z',
  alert_handled: false,
};

@Component({ template: '' })
class Watcher {
  readonly status = currentPrinterStatus();
}

describe('the printer status from the API', () => {
  afterEach(() => vi.useRealTimers());

  beforeEach(() => localStorage.clear());

  function setup() {
    vi.useFakeTimers();
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });

    const fixture = TestBed.createComponent(Watcher);
    const http = TestBed.inject(HttpTestingController);

    TestBed.tick();

    const answer = (body: object | null) =>
      http.expectOne((request) => request.url === STATUS).flush(body);
    const lines = () => {
      const { title, detail } = fixture.componentInstance.status();

      return [title, detail];
    };

    return { http, answer, lines };
  }

  it('is loading until the first answer, and only an empty one means no printer', () => {
    const { answer, lines } = setup();

    expect(lines()).toEqual(['Loading', 'one moment']);

    answer(null);

    expect(lines()).toEqual(['No printer connected', 'set in the server’s .env file']);
  });

  it('is unknown, not loading, when the first answer is a failure', () => {
    const { http, lines } = setup();

    http
      .expectOne((request) => request.url === STATUS)
      .flush(null, { status: 500, statusText: 'Failed' });
    TestBed.tick();

    expect(lines()).toEqual(['Status unknown', null]);
  });

  it('still says when the printer was last seen after a reload without the server', () => {
    setup().answer(headerStatus());
    TestBed.resetTestingModule();

    const { http, lines } = setup();

    http
      .expectOne((request) => request.url === STATUS)
      .flush(null, { status: 500, statusText: 'Failed' });
    TestBed.tick();

    expect(lines()[1]).toContain('last seen');
  });

  it('reads the kept time on the clock of the recording after a reload', () => {
    const first = setup();

    vi.setSystemTime(new Date('2026-12-24T17:00:00Z'));
    first.answer(headerStatus());
    TestBed.resetTestingModule();

    const { http, lines } = setup();

    http
      .expectOne((request) => request.url === STATUS)
      .flush(null, { status: 500, statusText: 'Failed' });
    TestBed.tick();

    // A time of day, not a date of almost a year ago.
    expect(lines()[1]).toBe('last seen 19:40');
  });

  it('reads the times on the clock of the printer and asks again every 5 s', () => {
    const { answer, lines } = setup();

    answer(headerStatus({ state: 'printing', progress_pct: 24.6 }));

    expect(lines()[0]).toBe('Printing, 24 %');

    vi.advanceTimersByTime(5_000);
    answer(headerStatus({ last_print: failure }));

    expect(lines()[0]).toBe('Print failed');
  });

  it('never calls a printer idle that sent a code nobody knows', () => {
    const { answer, lines } = setup();

    answer(headerStatus({ state: 'unrecognised' }));

    expect(lines()).toEqual(['State unknown', 'code not recognised']);
  });

  it('reads the end of a pause on the real clock, not on that of the recording', () => {
    // Before setup, because the clock of the page is read as soon as the source exists.
    vi.setSystemTime(new Date('2026-12-24T17:00:00Z'));
    const { answer, lines } = setup();

    answer(headerStatus({ watching_paused: true, watching_paused_until: '2026-12-24T18:20:00Z' }));

    expect(lines()).toEqual(['Not watching', 'paused until 19:20']);
  });
});
