import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { PAGE } from '../live/page-testing';
import { ConnectionPage } from './connection-page';

const NOW = '2026-01-15T17:26:00Z';

const DETAILS_URL = '/api/v1/printer/printers/p1/connection';

const STREAM = {
  usual_every_s: 5,
  unwatched_every_s: null,
  last_received_at: NOW,
  last_answer_at: NOW,
  lost_today: 0,
  tries_since: 0,
  next_try_at: null,
  unreadable: 0,
  problem: null,
};

function detailsWith(isPaused: boolean) {
  return {
    printer: {
      id: 'p1',
      display_name: 'Centauri Carbon 2',
      now: NOW,
      monitoring_paused: isPaused,
      active_attempt_id: 'print-1',
    },
    watching_paused_until: null,
    status: STREAM,
    camera: STREAM,
    support: { telemetry: 'supported' },
  };
}

async function open(isPaused: boolean) {
  vi.useFakeTimers({ now: Date.parse(NOW) });
  TestBed.configureTestingModule({
    providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
  });

  const element = TestBed.createComponent(ConnectionPage).nativeElement as HTMLElement;
  const http = TestBed.inject(HttpTestingController);

  TestBed.tick();
  http.expectOne('/api/v1/printer/page').flush({ ...PAGE, printer: { id: 'p1' } });
  TestBed.tick();
  http.expectOne(DETAILS_URL).flush(detailsWith(isPaused));
  TestBed.tick();

  const cards = () =>
    [...element.querySelectorAll('section.panel app-status')].map((one) => one.textContent.trim());

  return { element, http, cards };
}

describe('Connection details', () => {
  afterEach(() => vi.useRealTimers());

  it('says "Not watching" for both while the monitoring is paused', async () => {
    const { element, cards } = await open(true);

    expect(cards()).toEqual(['Not watching', 'Not watching']);
    expect(element.textContent).not.toContain('Working now');
  });

  it('stops saying "Working" when it can’t be loaded again', async () => {
    const { http, cards } = await open(false);

    expect(cards()).toEqual(['Working', 'Working']);

    await vi.advanceTimersByTimeAsync(5_000);
    http.expectOne(DETAILS_URL).flush({ detail: 'broken' }, { status: 500, statusText: 'x' });
    TestBed.tick();

    expect(cards()).toEqual(['Unknown', 'Unknown']);
  });
});
