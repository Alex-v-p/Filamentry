import { HttpClient, provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { serverTimeInterceptor } from '../api/interceptors';
import { createCameraFrames } from './camera-frame';
import { ServerClock } from '../format/server-clock';
import { Reading, TELEMETRY_THRESHOLDS, agedReading, ageReading } from './reading';

const START = Date.parse('2026-01-15T17:00:00Z');

function at(secondsAfterStart: number): string {
  return new Date(START + secondsAfterStart * 1000).toISOString();
}

describe('readings', () => {
  beforeEach(() => vi.useFakeTimers({ now: START }));

  afterEach(() => vi.useRealTimers());

  it('ages on a page that receives nothing new', () => {
    const source = signal<Reading<number>>({ state: 'fresh', value: 210, observed_at: at(0) });
    const reading = TestBed.runInInjectionContext(() => agedReading(source, TELEMETRY_THRESHOLDS));

    expect(reading().isLive).toBe(true);

    vi.advanceTimersByTime(31_000);
    expect(reading()).toMatchObject({ state: 'stale', value: 210, isLive: false });

    vi.advanceTimersByTime(90_000);
    expect(reading().state).toBe('unavailable');
  });

  it('does not trust a browser clock that runs behind', () => {
    // The stamp looks brand new, but the page has had it for a minute.
    const reading = { state: 'fresh', value: 1, observed_at: at(0) } as const;

    expect(ageReading(reading, START - 60_000, START, TELEMETRY_THRESHOLDS).state).toBe('stale');
  });

  it('shows live data on a device whose clock is wrong', () => {
    const source = signal<Reading<number>>({ state: 'fresh', value: 1, observed_at: at(600) });
    const serverClock = TestBed.inject(ServerClock);

    serverClock.observe(new Date(START + 600_000).toUTCString(), Date.now());

    const reading = TestBed.runInInjectionContext(() => agedReading(source, TELEMETRY_THRESHOLDS));

    expect(reading().isLive).toBe(true);

    vi.advanceTimersByTime(31_000);
    expect(reading().state).toBe('stale');
  });

  it('does not take a late answer for a wrong clock', () => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(withInterceptors([serverTimeInterceptor])),
        provideHttpClientTesting(),
      ],
    });

    const url = '/api/v1/printer/printers/p1';

    TestBed.inject(HttpClient).get(url).subscribe();
    vi.advanceTimersByTime(25_000);
    TestBed.inject(HttpTestingController)
      .expectOne(url)
      .flush({}, { headers: { Date: new Date(START).toUTCString() } });

    // It was 20 s old when the server stamped the answer, so it is 45 s old now.
    const reading = { state: 'fresh', value: 1, observed_at: at(-20) } as const;
    const offsetMs = TestBed.inject(ServerClock).offsetMs();

    expect(ageReading(reading, Date.now(), Date.now(), TELEMETRY_THRESHOLDS, offsetMs).state).toBe(
      'stale',
    );
  });

  it('never shows a future or missing time as live', () => {
    const future = { state: 'fresh', value: 1, observed_at: at(60) } as const;
    const timeless = { state: 'fresh', value: 1 } as const;

    expect(ageReading(future, START, START, TELEMETRY_THRESHOLDS).state).toBe('stale');
    expect(ageReading(timeless, START, START, TELEMETRY_THRESHOLDS)).toMatchObject({
      state: 'unknown',
      value: null,
    });
  });

  it('leaves the other states as they are', () => {
    for (const state of ['unsupported', 'permission_denied', 'unavailable'] as const) {
      expect(ageReading({ state }, START, START, TELEMETRY_THRESHOLDS).state).toBe(state);
    }

    expect(ageReading(undefined, START, START, TELEMETRY_THRESHOLDS).state).toBe('unknown');
  });
});

describe('camera frames', () => {
  const url = '/api/v1/printer/printers/p1/camera/frame';
  let created = 0;
  const revoked: string[] = [];

  beforeEach(() => {
    vi.useFakeTimers({ now: START });
    created = 0;
    revoked.length = 0;
    URL.createObjectURL = () => `blob:${++created}`;
    URL.revokeObjectURL = (value) => void revoked.push(value);
  });

  afterEach(() => vi.useRealTimers());

  function setup(clockOffsetMs?: () => number) {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });

    const camera = TestBed.runInInjectionContext(() => createCameraFrames(url, clockOffsetMs));
    const http = TestBed.inject(HttpTestingController);

    camera.start();

    const send = (picture: number) =>
      http.expectOne(url).flush(new Uint8Array([picture]).buffer, {
        headers: {
          'X-Received-At': new Date(Date.now() + (clockOffsetMs?.() ?? 0)).toISOString(),
        },
      });
    const refuse = (status: number, code: string) =>
      http
        .expectOne(url)
        .flush(
          new Uint8Array(new TextEncoder().encode(JSON.stringify({ code, detail: code }))).buffer,
          {
            status,
            statusText: 'x',
          },
        );

    return { camera, http, send, refuse };
  }

  it('is live only while new pictures arrive, and releases the old ones', () => {
    const { camera, http, send } = setup();

    expect(camera.status()).toBe('connecting');

    send(1);
    expect(camera.status()).toBe('live');

    vi.advanceTimersByTime(3000);
    send(2);
    expect(revoked).toEqual(['blob:1']);

    vi.advanceTimersByTime(3000);

    const hanging = http.expectOne(url);

    vi.advanceTimersByTime(10_000);
    expect(camera.status()).toBe('stalled');
    expect(camera.frameUrl()).toBe('blob:2');
    expect(hanging.cancelled).toBe(true);
  });

  it('counts the age on the clock of a recording from another day', () => {
    const { camera, send } = setup(() => -90 * 86_400_000);

    send(1);
    expect(camera.status()).toBe('live');

    vi.advanceTimersByTime(12_000);
    expect(camera.status()).toBe('stalled');
  });

  it('flags a picture that stays identical for 30 s', () => {
    const { camera, send } = setup();

    for (let picture = 0; picture < 10; picture++) {
      send(1);
      vi.advanceTimersByTime(3000);
    }

    expect(camera.status()).toBe('live');

    send(1);
    expect(camera.status()).toBe('may_be_frozen');
    expect(created).toBe(1);
  });

  it('keeps the last picture while the camera is unavailable', () => {
    const { camera, send, refuse } = setup();

    send(1);
    vi.advanceTimersByTime(3000);
    refuse(503, 'camera_unavailable');

    expect(camera.status()).toBe('unavailable');
    expect(camera.frameUrl()).toBe('blob:1');
  });

  it('stops asking a printer without a camera', () => {
    const { camera, http, refuse } = setup();

    refuse(404, 'camera_unsupported');
    vi.advanceTimersByTime(60_000);

    expect(camera.status()).toBe('unsupported');
    http.expectNone(url);
  });

  it('aborts and releases everything when the page goes away', () => {
    const { http, send } = setup();

    send(1);
    vi.advanceTimersByTime(3000);

    const pending = http.expectOne(url);

    TestBed.resetTestingModule();

    expect(pending.cancelled).toBe(true);
    expect(revoked).toEqual(['blob:1']);
  });
});
