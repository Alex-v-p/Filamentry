import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { type Provider, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { ActivatedRoute, convertToParamMap } from '@angular/router';
import { of } from 'rxjs';

import { DemoState } from '../../../core/demo/demo-state';
import { Clock } from '../../../core/format/clock';
import { PRINTER_STATUS_SOURCE } from '../../../core/shell/shell-sources';
import type { AttemptView } from '../../../shared/prints/result-form/api-types';
import { SavedMessages } from '../../../shared/prints/result-form/saved-messages';
import { cleanUpPage, setUpSurfaces, settle } from '../../../shared/ui/surface/surface-testing';
import { PrintPage } from './print-page';

const BLACK = { spool_id: 'black', label: 'Black A', code: 'B-04', colour_hex: '#000000' };

const WHITE = { spool_id: 'white', label: 'White', code: 'W-01', colour_hex: '#ffffff' };

const PRINT = {
  attempt: {
    id: 'print-1',
    version: 2,
    label: 'Test clip',
    origin: 'manual',
    is_demo: false,
    state: 'succeeded',
    contents: [{ model_name: 'Clip' }],
    match: null,
    planned_run_id: null,
    started_at: '2026-01-15T18:00:00Z',
    ended_by: '2026-01-15T18:30:00Z',
    ended_after: null,
    end_seen: true,
    confirmed_at: null,
    waiting_because: null,
    removed_at: null,
    usage_lines: [],
  },
  end: { ended_by: '2026-01-15T18:30:00Z' },
  model_name: 'Clip',
  picture: null,
  progress_pct: null,
  duration_s: 1800,
  slots_at_start: [
    { channel: 1, content: 'spool', spool: BLACK, net_g: '192.000' },
    { channel: 2, content: 'spool', spool: WHITE, net_g: '80.000' },
    { channel: 3, content: 'unknown', spool: null, net_g: null },
  ],
  cost_lines: [],
  removal: null,
  planned: null,
  plans: { at_start: null, accepted_during: null },
};

const line = (spool: typeof BLACK, channel: number) => ({
  spool,
  channel,
  before_g: '192.000',
  suggested_g: '9.000',
  origin: 'slicer',
});

async function openPrint(providers: Provider[] = []) {
  const params = convertToParamMap({ id: 'print-1' });

  TestBed.configureTestingModule({
    providers: [provideHttpClient(), provideHttpClientTesting()],
  });
  await setUpSurfaces({
    providers: [
      ...providers,
      {
        provide: ActivatedRoute,
        useValue: { paramMap: of(params), snapshot: { paramMap: params, routeConfig: null } },
      },
    ],
  });

  return {
    fixture: TestBed.createComponent(PrintPage),
    http: TestBed.inject(HttpTestingController),
  };
}

describe('the page of one print', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    cleanUpPage();
  });

  it.each([
    ['2026-12-28T10:00:00Z', false, false, '28 Dec, 11:00'],
    ['2025-12-28T10:00:00Z', false, false, '28 Dec 2025, 11:00'],
    ['2026-12-28T10:00:00Z', true, true, '28 Dec 2026, 11:00'],
    ['2026-12-28T10:00:00Z', true, false, '28 Dec, 11:00'],
    ['2026-12-28T10:00:00Z', false, true, '28 Dec, 11:00'],
  ])(
    'shows the acceptance date %s (demo plan: %s, full demo dates: %s)',
    async (acceptedAt, isDemo, fullDemoDates, expected) => {
      const recordedNow = Date.parse('2026-12-29T12:00:00Z');
      const followsRecording = isDemo && !fullDemoDates;
      const now = followsRecording ? Date.parse('2027-01-03T12:00:00Z') : recordedNow;
      vi.spyOn(Date, 'now').mockReturnValue(now);
      const { fixture, http } = await openPrint([
        { provide: Clock, useValue: { now: signal(now) } },
        {
          provide: DemoState,
          useValue: { usesFullDates: signal(fullDemoDates), showsMarks: signal(true) },
        },
        {
          provide: PRINTER_STATUS_SOURCE,
          useValue: {
            snapshot: signal({ clockOffsetMs: followsRecording ? recordedNow - now : 0 }),
          },
        },
      ]);
      await settle();
      http.expectOne('/api/v1/printer/prints/print-1').flush({
        ...PRINT,
        plans: {
          accepted_during: null,
          at_start: {
            plan_id: 'earlier-plan',
            number: 2,
            accepted_at: acceptedAt,
            plates: 1,
            reserved_g: '12',
            is_demo: isDemo,
            is_accepted_now: false,
          },
        },
      });
      await settle();

      expect(fixture.nativeElement.textContent).toContain(`Version 2, accepted ${expected}.`);
    },
  );

  it('draws filled observation lanes with times and names the gaps in the table', async () => {
    const { fixture, http } = await openPrint();
    const attempt = { ...PRINT.attempt, origin: 'observed' };

    await settle();
    http.expectOne('/api/v1/printer/prints/print-1').flush({ ...PRINT, attempt });
    await settle();
    http.expectOne('/api/v1/printer/attempts/print-1/form').flush({ lines: [] });
    http
      .expectOne((request) => request.url === '/api/v1/printer/attempts/print-1/timeline')
      .flush({
        items: [
          {
            kind: 'status_gap',
            began_at: '2026-01-15T18:10:00Z',
            ended_at: '2026-01-15T18:20:00Z',
            values: {},
          },
        ],
        total: 1,
      });
    await settle();

    const page = fixture.nativeElement as HTMLElement;
    const timeline = [...page.querySelectorAll('section')].find(
      (section) => section.querySelector('h2')?.textContent.trim() === 'What was seen',
    )!;
    const tracks = timeline.querySelector('table')?.previousElementSibling;
    expect(tracks?.textContent).toContain('19:00 to 19:30');
    expect(tracks?.querySelectorAll('span.bg-ink')).toHaveLength(3);
    expect(tracks?.querySelectorAll('span.hatch')).toHaveLength(1);
    expect(timeline.querySelector('tbody')?.textContent).toContain('19:10 to 19:20');
    expect(timeline.querySelector('tbody')?.textContent).toContain('Status not observed');
  });

  it('shows the saved fit before the print page reload answers', async () => {
    const { fixture, http } = await openPrint();
    const attempt = {
      ...PRINT.attempt,
      owner_result: 'good',
      confirmed_at: '2026-01-15T18:31:00Z',
      contents: [{ model_name: 'Clip', copies: 1, good: 1, fit: 'fit_confirmed' }],
    };

    await settle();
    http.expectOne('/api/v1/printer/prints/print-1').flush({ ...PRINT, attempt });
    await settle();
    http.expectOne('/api/v1/printer/attempts/print-1/form').flush({ lines: [] });
    await settle();

    const element = fixture.nativeElement as HTMLElement;
    expect(element.textContent).toContain('1 of 1 good, Fits');

    const saved = {
      ...attempt,
      version: 3,
      contents: [{ ...attempt.contents[0], fit: 'poor_fit' }],
    } as unknown as AttemptView;
    TestBed.inject(SavedMessages).saved({
      use: 'change',
      name: 'Clip',
      view: saved,
      effect: null,
      isPhone: false,
    });
    await settle();

    expect(element.textContent).toContain('1 of 1 good, Doesn’t fit');
    http.expectOne('/api/v1/printer/prints/print-1').flush({ ...PRINT, attempt: saved });
    http.expectOne('/api/v1/printer/attempts/print-1/form').flush({ lines: [] });
    fixture.destroy();
  });

  it('previews Done from the running print without opening a second form', async () => {
    const { fixture, http } = await openPrint();
    const attempt = {
      ...PRINT.attempt,
      state: 'running',
      ended_by: null,
      contents: [{ model_name: 'Clip', copies: 4 }],
      suggested_lines: [{ spool_id: 'black', channel: 1, estimate_g: '12.345', suggested_g: null }],
    };

    await settle();
    http.expectOne('/api/v1/printer/prints/print-1').flush({ ...PRINT, attempt });
    await settle();

    http.expectNone('/api/v1/printer/attempts/print-1/form');
    const card = (fixture.nativeElement as HTMLElement).querySelector('app-quick-print-actions')!;
    expect(card.textContent).toContain('4 good pieces');
    expect(card.textContent).toContain('≈12.345 g · Black A');
    fixture.destroy();
  });

  it('updates the slot heading and its contents together when a logged print ends', async () => {
    const { fixture, http } = await openPrint();
    const element = fixture.nativeElement as HTMLElement;
    const running = {
      ...PRINT,
      attempt: { ...PRINT.attempt, state: 'running', ended_by: null },
      end: { ended_by: null },
      slots_at_start: [{ channel: 1, content: 'spool', spool: WHITE, net_g: null }],
    };

    await settle();
    http.expectOne('/api/v1/printer/prints/print-1').flush(running);
    await settle();

    const slotSection = (heading: string) =>
      [...element.querySelectorAll('h2')]
        .find((one) => one.textContent.trim() === heading)
        ?.closest('section')?.textContent;

    expect(slotSection('Your spools now')).toContain('White');

    const saved = { ...PRINT.attempt, version: 3 } as unknown as AttemptView;
    TestBed.inject(SavedMessages).saved({
      use: 'change',
      name: 'Clip',
      view: saved,
      effect: null,
      isPhone: false,
    });
    await settle();

    expect(slotSection('Your spools now')).toContain('White');
    expect(slotSection('Your spools at that time')).toBeUndefined();

    http.expectOne('/api/v1/printer/prints/print-1').flush({ ...PRINT, attempt: saved });
    await settle();
    http.expectOne('/api/v1/printer/attempts/print-1/form').flush({ lines: [] });
    await settle();

    expect(slotSection('Your spools now')).toBeUndefined();
    expect(slotSection('Your spools at that time')).toContain('Black A');
    fixture.destroy();
  });

  it.each([
    {
      isDemo: true,
      showsFullDates: false,
      startedAt: PRINT.attempt.started_at,
      text: 'today, 19:00',
    },
    {
      isDemo: true,
      showsFullDates: true,
      startedAt: PRINT.attempt.started_at,
      text: 'Thu 15 Jan 2026, 19:00',
    },
    {
      isDemo: false,
      showsFullDates: false,
      startedAt: PRINT.attempt.started_at,
      text: '15 Jan 2026, 19:00',
    },
    {
      isDemo: false,
      showsFullDates: false,
      startedAt: '2027-01-15T18:00:00Z',
      text: 'today, 19:00',
    },
  ])(
    'shows the manual start as $text (demo print: $isDemo, full demo dates: $showsFullDates)',
    async ({ isDemo, showsFullDates, startedAt, text }) => {
      const now = Date.parse('2027-01-15T19:00:00Z');
      const recordedNow = Date.parse('2026-01-15T19:00:00Z');
      const { fixture, http } = await openPrint([
        { provide: Clock, useValue: { now: signal(now) } },
        {
          provide: DemoState,
          useValue: { usesFullDates: signal(showsFullDates), showsMarks: signal(true) },
        },
        {
          provide: PRINTER_STATUS_SOURCE,
          useValue: { snapshot: signal({ clockOffsetMs: showsFullDates ? 0 : recordedNow - now }) },
        },
      ]);
      await settle();
      http.expectOne('/api/v1/printer/prints/print-1').flush({
        ...PRINT,
        attempt: { ...PRINT.attempt, is_demo: isDemo, started_at: startedAt },
      });
      await settle();

      const start = fixture.nativeElement.querySelector(
        `time[datetime="${startedAt}"]`,
      ) as HTMLTimeElement;
      expect(start.closest('p')?.textContent?.replace(/\s+/g, ' ').trim()).toBe(`Started ${text}`);
    },
  );

  it('shows the saved start and calls each slot by its filament number', async () => {
    vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2026-01-20T12:00:00Z'));

    const params = convertToParamMap({ id: 'print-1' });

    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    await setUpSurfaces({
      providers: [
        {
          provide: ActivatedRoute,
          useValue: { paramMap: of(params), snapshot: { paramMap: params, routeConfig: null } },
        },
      ],
    });

    const fixture = TestBed.createComponent(PrintPage);
    const http = TestBed.inject(HttpTestingController);

    await settle();
    http.expectOne('/api/v1/printer/prints/print-1').flush(PRINT);
    await settle();
    http
      .expectOne('/api/v1/printer/attempts/print-1/form')
      .flush({ lines: [line(BLACK, 1), line(WHITE, 2)], proposal: null, same_print: null });
    await settle();

    const element = fixture.nativeElement as HTMLElement;
    const textOf = (one: Element) => one.textContent.replace(/\s+/g, ' ').trim();
    const used = [...element.querySelectorAll('ul.panel li')].map(textOf);
    const loaded = [...element.querySelectorAll('dl > div')].map((one) =>
      [...one.children].map(textOf),
    );

    expect(textOf(element)).toContain('Started Thu 15 Jan, 19:00');
    expect(used[0]).toMatch(/^Black A B-04.*Slot 1Before/);
    expect(used[1]).toMatch(/^White W-01.*Slot 2Before/);
    expect(loaded).toEqual([
      ['Slot 1', 'Black A B-04, 192 g'],
      ['Slot 2', 'White W-01, 80 g'],
      ['Slot 3', 'Unknown'],
    ]);

    fixture.destroy();
  });
});
