import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import type { components } from '../api/generated/api';
import { DemoState } from '../demo/demo-state';
import { Connection } from './connection';
import { DEMO_STRIP_TEXTS, DemoStrip } from './demo-strip';

type Answer = components['schemas']['DemoState'];

const RECORDED_DEMO: Answer = {
  demo_data_loaded: true,
  printer_source: 'demo',
  show_demo_marks: false,
};

const NO_SAMPLES: Answer = { ...RECORDED_DEMO, demo_data_loaded: false };

describe('DemoStrip', () => {
  afterEach(() => vi.useRealTimers());

  it('asks again after a failed first read', async () => {
    vi.useFakeTimers();
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });

    const fixture = TestBed.createComponent(DemoStrip);
    const http = TestBed.inject(HttpTestingController);

    TestBed.tick();
    http.expectOne('/api/v1/printer/demo-state').flush({}, { status: 503, statusText: 'test' });
    TestBed.tick();
    await vi.advanceTimersByTimeAsync(10_000);
    http.expectOne('/api/v1/printer/demo-state').flush(RECORDED_DEMO);
    TestBed.tick();

    expect((fixture.nativeElement as HTMLElement).querySelector('.demo')).not.toBeNull();
  });

  it('asks again every 30 s, so that the words follow the server', async () => {
    vi.useFakeTimers();
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });

    const fixture = TestBed.createComponent(DemoStrip);
    const http = TestBed.inject(HttpTestingController);

    TestBed.tick();
    http.expectOne('/api/v1/printer/demo-state').flush(RECORDED_DEMO);

    await vi.advanceTimersByTimeAsync(30_000);
    http.expectOne('/api/v1/printer/demo-state').flush(NO_SAMPLES);
    TestBed.tick();

    expect((fixture.nativeElement as HTMLElement).querySelector('.demo')).toBeNull();
  });

  it('stays when the read after a reconnect fails, and follows the next answer', async () => {
    vi.useFakeTimers();

    const restored = signal(0);

    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: Connection, useValue: { restored } },
      ],
    });

    const fixture = TestBed.createComponent(DemoStrip);
    const http = TestBed.inject(HttpTestingController);
    const strip = () => (fixture.nativeElement as HTMLElement).querySelector('.demo');

    TestBed.tick();
    http.expectOne('/api/v1/printer/demo-state').flush(RECORDED_DEMO);

    restored.set(1);
    TestBed.tick();
    http.expectOne('/api/v1/printer/demo-state').flush({}, { status: 503, statusText: 'test' });
    TestBed.tick();
    expect(strip()).not.toBeNull();

    await vi.advanceTimersByTimeAsync(10_000);
    http.expectOne('/api/v1/printer/demo-state').flush(NO_SAMPLES);
    TestBed.tick();
    expect(strip()).toBeNull();
  });

  it.each([
    { source: 'demo', marks: false, strip: 'demo', fullDates: false },
    { source: 'demo', marks: true, strip: 'demo-marked', fullDates: false },
    { source: 'cc2', marks: true, strip: 'own-printer', fullDates: true },
    { source: 'off', marks: true, strip: 'off', fullDates: true },
  ] as const)(
    'follows the server with source $source and marks $marks',
    ({ source, marks, strip, fullDates }) => {
      TestBed.configureTestingModule({
        providers: [provideHttpClient(), provideHttpClientTesting()],
      });

      const fixture = TestBed.createComponent(DemoStrip);
      const state = TestBed.inject(DemoState);

      TestBed.tick();
      TestBed.inject(HttpTestingController)
        .expectOne('/api/v1/printer/demo-state')
        .flush({ demo_data_loaded: true, printer_source: source, show_demo_marks: marks });
      TestBed.tick();

      expect(state.strip()).toBe(strip);
      expect(state.showsMarks()).toBe(marks);
      expect(state.usesFullDates()).toBe(fullDates);
      expect((fixture.nativeElement as HTMLElement).textContent).toContain(DEMO_STRIP_TEXTS[strip]);
    },
  );
});
