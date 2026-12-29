import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { DemoState } from '../../../core/demo/demo-state';
import type { PlanPageData } from '../data/plan-page-store';
import { AcceptedPlan } from './accepted-plan';

const plate = { run_id: 'r1', plate_id: 'p1', number: '01', name: 'Clip tests', part_names: [] };

const data = {
  page: {
    state: 'plan',
    now: '2026-01-15T17:16:00Z',
    title: 'NAS enclosure',
    plan: { accepted_at: '2026-01-15T17:10:00Z' },
    headline: {
      code: 'be_back_today',
      at: '2026-01-15T18:01:00Z',
      is_tentative: false,
      starts: plate,
      takes_off: null,
      latest_arrival_at: null,
      be_on_time: true,
      risky_plate: null,
    },
    panel: null,
    running: null,
    totals: {
      plates_planned: 1,
      plates_total: 1,
      print_s: null,
      swap_s: null,
      waiting_s: null,
      last_print_ends_at: null,
      off_bed_at: null,
    },
    days: [],
    visits: [],
    projects: [],
    to_confirm: null,
    spools: [],
    to_weigh: null,
    rules: {
      prints_may_run_overnight: true,
      avoid_night_ends: false,
      fewer_loads: false,
      avoid_leftovers: false,
      finish_later_s: 0,
      swap_time_s: 900,
      first_project_name: null,
    },
    open_fit_checks: 0,
    left_out: 0,
  },
  rows: [],
  platesTotal: 0,
  hours: null,
} as unknown as PlanPageData;

describe('AcceptedPlan', () => {
  it('marks a demo plan once and keeps the row mark in a mixed plan', () => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        { provide: DemoState, useValue: { showsMarks: () => true } },
      ],
    });
    const fixture = TestBed.createComponent(AcceptedPlan);
    const rows = [
      {
        plate: { ...plate, is_demo: true },
        status: 'planned',
        lines: [],
        times: { starts_at: null, ends_at: null },
      },
    ];
    const show = (is_demo: boolean) => {
      fixture.componentRef.setInput('data', { ...data, page: { ...data.page, is_demo }, rows });
      fixture.detectChanges();
      return fixture.nativeElement as HTMLElement;
    };

    const sample = show(true);
    expect(sample.querySelector('app-demo-mark')?.textContent).toContain('Demo');
    expect(sample.querySelector('app-plate-table')?.textContent).not.toContain('Demo');
    expect(show(false).querySelector('app-plate-table')?.textContent).toContain('Demo');
  });

  it('names the running print alongside its plate status without inventing progress', () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });

    const fixture = TestBed.createComponent(AcceptedPlan);

    fixture.componentRef.setInput('data', {
      ...data,
      page: {
        ...data.page,
        running: { attempt_id: 'a1', plate, name: 'Synthetic clip' },
      },
      rows: [
        {
          plate,
          attempt_id: 'a1',
          status: 'printing',
          progress_pct: null,
          lines: [],
          times: { starts_at: null, ends_at: null },
        },
      ],
    });
    fixture.detectChanges();

    const table = (fixture.nativeElement as HTMLElement).querySelector('app-plate-table');

    expect(table?.textContent).toContain('Printing: Synthetic clip');
    expect(table?.textContent).not.toContain('0 %');
  });

  it('waits for the fit before starting the next plate even if another run has the same plate ID', () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });
    const fixture = TestBed.createComponent(AcceptedPlan);
    const testPlate = { ...plate, run_id: 'test', name: 'Test clip' };
    const next = {
      plate,
      status: 'waits_for_fit',
      times: { starts_at: null, ends_at: null },
      lines: [],
      waits_for_fit_of: testPlate,
    };

    fixture.componentRef.setInput('data', {
      ...data,
      page: {
        ...data.page,
        headline: { ...data.page.headline, code: 'take_it_off', takes_off: testPlate },
      },
      rows: [{ ...next, plate: testPlate, status: 'to_confirm', waits_for_fit_of: null }, next],
    });
    fixture.detectChanges();

    const heading = (fixture.nativeElement as HTMLElement).querySelector('h2.display')!;
    expect(heading.textContent?.trim()).toBe('Take off Test clip');
    expect(heading.parentElement?.textContent).toContain(
      'Check the fit before starting Clip tests from OrcaSlicer.',
    );
  });

  it('asks the owner to wait if the current print is still running at its forecast swap', () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });
    const fixture = TestBed.createComponent(AcceptedPlan);

    fixture.componentRef.setInput('data', {
      ...data,
      page: {
        ...data.page,
        headline: { ...data.page.headline, code: 'take_it_off' },
        running: { attempt_id: 'a1', plate: null, name: 'Test clip' },
      },
    });
    fixture.detectChanges();

    const heading = (fixture.nativeElement as HTMLElement).querySelector('h2.display')!;
    expect(heading.parentElement?.textContent?.trim()).toBe('Wait for the current print to end');
  });

  it('says that times are tentative while a repeat waits for its slice', () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });

    const fixture = TestBed.createComponent(AcceptedPlan);
    const times = {
      starts_at: '2026-01-15T18:00:00Z',
      ends_at: '2026-01-15T20:00:00Z',
      start_is_tentative: false,
      end_is_tentative: true,
    };

    fixture.componentRef.setInput('data', {
      ...data,
      page: {
        ...data.page,
        visits: [
          {
            is_tentative: true,
            steps: [
              {
                at: '2026-01-15T20:00:00Z',
                is_tentative: true,
                starts: null,
                takes_off: null,
                checks_fit_of: null,
                lines: [],
              },
            ],
          },
        ],
        totals: {
          ...data.page.totals,
          last_print_ends_at: '2026-01-15T20:00:00Z',
        },
      },
      rows: [
        {
          plate,
          status: 'waits_for_slice',
          is_placeholder: true,
          place: 1,
          lines: [],
          times,
          left_out: null,
          waits_for_fit_of: null,
        },
      ],
    });
    fixture.detectChanges();

    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';

    expect(text).toContain('Every time after the second test is tentative until the new slice');
    expect(text).toContain('about today at 21:00, tentative until the new slice is in.');
  });

  it('stops waiting for the slice once it is in, and keeps the times tentative', () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });

    const fixture = TestBed.createComponent(AcceptedPlan);

    fixture.componentRef.setInput('data', {
      ...data,
      page: {
        ...data.page,
        totals: { ...data.page.totals, last_print_ends_at: '2026-01-15T20:00:00Z' },
      },
      rows: [
        {
          plate,
          // The flag of the accepted plan stays; only the status says that the slice is missing.
          status: 'planned',
          is_placeholder: true,
          place: 1,
          lines: [],
          times: {
            starts_at: '2026-01-15T18:00:00Z',
            ends_at: '2026-01-15T20:00:00Z',
            start_is_tentative: false,
            end_is_tentative: true,
          },
          left_out: null,
          waits_for_fit_of: null,
        },
      ],
    });
    fixture.detectChanges();

    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';

    expect(text).toContain('about today at 21:00, tentative');
    expect(text).not.toContain('until the new slice is in');
  });

  it('says that a plan of another printer source needs a new one, with full dates', () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });

    const fixture = TestBed.createComponent(AcceptedPlan);
    const commands: unknown[] = [];

    fixture.componentInstance.commanded.subscribe((command) => commands.push(command));
    fixture.componentRef.setInput('data', {
      ...data,
      page: {
        ...data.page,
        headline: null,
        is_demo: false,
        totals: { ...data.page.totals, last_print_ends_at: '2026-12-28T13:09:00Z' },
        visits: [
          {
            is_tentative: false,
            steps: [
              {
                at: '2026-12-28T09:39:00Z',
                is_tentative: false,
                starts: plate,
                takes_off: null,
                checks_fit_of: null,
                lines: [],
              },
            ],
          },
        ],
      },
    });
    fixture.detectChanges();

    const element = fixture.nativeElement as HTMLElement;

    expect(element.textContent).toContain('Times use another printer clock');
    expect(element.textContent).toContain('keeps its filament reserved');
    expect(element.textContent).toContain('The last print ends Mon 28 Dec 2026, 14:09');
    expect(element.textContent).not.toContain('When you’re needed');

    [...element.querySelectorAll('button')]
      .find((button) => button.textContent?.includes('Calculate again'))!
      .click();

    expect(commands).toEqual([{ kind: 'calculate', cause: 'calculated_again' }]);
  });

  it('asks nothing for a sample plan beside another source', () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });

    const fixture = TestBed.createComponent(AcceptedPlan);

    fixture.componentRef.setInput('data', {
      ...data,
      page: { ...data.page, headline: null, is_demo: true },
    });
    fixture.detectChanges();

    expect((fixture.nativeElement as HTMLElement).textContent).not.toContain(
      'Times use another printer clock',
    );
  });

  it('says what to do next and keeps unknown times unknown', () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });

    const fixture = TestBed.createComponent(AcceptedPlan);

    fixture.componentRef.setInput('data', data);
    fixture.detectChanges();

    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';

    expect(text).toContain('Be back at 19:01');
    expect(text).toContain('Be on time, the next visit depends on it.');
    expect(text).toContain('The end of the last print is unknown.');
    expect(text).toContain('Unknown');
    expect(text).not.toContain('0 min');
  });
});
