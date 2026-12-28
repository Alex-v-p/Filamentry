import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { Clock } from '../../../core/format/clock';
import { forgetKeptSaves } from '../../../core/saves/save-testing';
import { PRINTER_STATUS_SOURCE } from '../../../core/shell/shell-sources';
import { DetectionPage } from './detection-page';
import type { DetectionPageView } from './detection-words';

const PAGE: DetectionPageView = {
  source: 'own',
  settings: { sensitivity: 'normal', persistence_s: 30, keep_recent_s: 1800, version: 1 },
  switches: [
    { source: 'own', is_on: false, changed_at: null, blocked_by: 'trial_needed', version: 0 },
  ],
  this_print: null,
  earlier_prints: [],
  model: {
    name: null,
    node_name: 'AI computer',
    state: 'not_configured',
    not_checking_since: null,
    changed_since_trial: false,
  },
  trial: null,
  recent_pictures: { count: 0, size_bytes: null },
  expected_sizes: {},
};

describe('the page Camera detection', () => {
  afterEach(() => forgetKeptSaves());

  it('keeps the model name and date together above the result', async () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });

    const fixture = TestBed.createComponent(DetectionPage);
    const http = TestBed.inject(HttpTestingController);
    const element: HTMLElement = fixture.nativeElement;
    const name = 'Long multipart model for workshop storage';

    fixture.detectChanges();
    const request = await vi.waitFor(() => http.expectOne('/api/v1/ai/detection/page'));
    request.flush({
      ...PAGE,
      earlier_prints: [
        {
          attempt_id: 'earlier',
          alerts: [],
          coverage: null,
          is_demo: false,
          name,
          started_at: '2025-01-15T18:00:00Z',
        },
      ],
    } satisfies DetectionPageView);
    fixture.detectChanges();

    const link = [...element.querySelectorAll('a')].find((item) =>
      item.textContent?.includes(name),
    );
    const [heading, result] = Array.from(link?.children ?? []);

    expect(link?.classList.contains('min-h-11')).toBe(true);
    expect(heading?.classList.contains('flex')).toBe(true);
    expect(heading?.querySelector('.min-w-0.truncate')?.textContent?.trim()).toBe(name);
    expect(heading?.querySelector('.whitespace-nowrap')?.textContent).toMatch(/15 Jan/);
    expect(result?.textContent).toContain('Not checked');
  });

  it('says that the demo supplies its findings when detection is on', async () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });

    const fixture = TestBed.createComponent(DetectionPage);
    const http = TestBed.inject(HttpTestingController);
    const element: HTMLElement = fixture.nativeElement;

    fixture.detectChanges();

    const request = await vi.waitFor(() => http.expectOne('/api/v1/ai/detection/page'));
    request.flush({
      ...PAGE,
      source: 'demo',
      switches: [{ source: 'demo', is_on: true, changed_at: null, blocked_by: null, version: 1 }],
    } satisfies DetectionPageView);
    fixture.detectChanges();

    expect(element.textContent).toContain('Its findings come with the recording.');
    expect(element.textContent).not.toContain('Checks one picture every 30 s');
  });

  it.each([
    ['demo', 'Thu 15 Jan'],
    ['own', 'Thu 15 Jan 2026'],
  ] as const)(
    'uses the right year for earlier demo prints with source %s',
    async (source, date) => {
      const now = Date.parse('2027-01-16T18:00:00Z');
      const recordedNow = Date.parse('2026-01-15T18:00:00Z');

      TestBed.configureTestingModule({
        providers: [
          provideHttpClient(),
          provideHttpClientTesting(),
          provideRouter([]),
          { provide: Clock, useValue: { now: signal(now) } },
          {
            provide: PRINTER_STATUS_SOURCE,
            useValue: { snapshot: signal({ clockOffsetMs: recordedNow - now }) },
          },
        ],
      });

      const fixture = TestBed.createComponent(DetectionPage);
      const http = TestBed.inject(HttpTestingController);
      const element: HTMLElement = fixture.nativeElement;

      fixture.detectChanges();
      const request = await vi.waitFor(() => http.expectOne('/api/v1/ai/detection/page'));
      request.flush({
        ...PAGE,
        source,
        earlier_prints: [
          {
            attempt_id: 'earlier',
            alerts: [],
            coverage: null,
            is_demo: true,
            name: 'Recorded print',
            started_at: '2026-01-15T17:00:00Z',
          },
        ],
      } satisfies DetectionPageView);
      fixture.detectChanges();

      const link = [...element.querySelectorAll('a')].find((item) =>
        item.textContent?.includes('Recorded print'),
      );
      expect(link?.querySelector('.whitespace-nowrap')?.textContent?.trim()).toBe(date);
    },
  );

  it('says that a trial with sample pictures was not tried on the camera', async () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });

    const fixture = TestBed.createComponent(DetectionPage);
    const http = TestBed.inject(HttpTestingController);
    const element: HTMLElement = fixture.nativeElement;

    fixture.detectChanges();

    const request = await vi.waitFor(() => http.expectOne('/api/v1/ai/detection/page'));

    request.flush({
      ...PAGE,
      switches: [{ source: 'own', is_on: true, changed_at: null, blocked_by: null, version: 1 }],
      trial: {
        kind: 'sample',
        is_example: false,
        sensitivity: 'normal',
        failures_found: 7,
        failures: 12,
        false_alarms: 3,
        fine_s: 3600,
      },
    } satisfies DetectionPageView);
    fixture.detectChanges();

    expect(element.textContent).toContain('Trial with sample pictures');
    expect(element.textContent).not.toContain('Your trial');
    expect(element.textContent).toContain('Try it with my pictures');
  });

  it('leads to the trial instead of turning detection on without one', async () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });

    const fixture = TestBed.createComponent(DetectionPage);
    const http = TestBed.inject(HttpTestingController);
    const element: HTMLElement = fixture.nativeElement;

    fixture.detectChanges();

    const request = await vi.waitFor(() => http.expectOne('/api/v1/ai/detection/page'));

    request.flush(PAGE);
    fixture.detectChanges();

    element.querySelector<HTMLButtonElement>('[aria-labelledby="watch-label"]')!.click();
    fixture.detectChanges();

    expect(element.textContent).toContain('Start a trial');
    expect(http.match((sent) => sent.url === '/api/v1/ai/detection/switch')).toEqual([]);
  });
});
