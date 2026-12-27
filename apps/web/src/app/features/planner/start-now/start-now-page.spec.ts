import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { FORM_SURFACES } from '../../../shared/ui/forms';
import { Surfaces } from '../../../shared/ui/surface';

import { StartNowPage } from './start-now-page';

const spool = (id: string, label: string) => ({
  spool_id: id,
  label,
  code: null,
  colour_hex: null,
});

const row = {
  run_id: null,
  plate_id: 'sign',
  model_id: 'model',
  name: 'Name plate',
  number: null,
  project_name: null,
  is_demo: false,
  duration_s: 3600,
  spools: [],
  shape_not_checked: true,
  waste_missing: true,
  times: { ends_at: '2026-01-15T20:00:00Z' },
  effect: 'no_plan',
  delays_plan_s: null,
  plan_ends_before_at: null,
  plan_ends_now_at: null,
  left_after_g: null,
};

const VIEW = {
  end_is_unknown: false,
  free_at: '2026-01-15T18:00:00Z',
  first_start_at: '2026-01-15T18:15:00Z',
  back_at: '2026-01-16T06:00:00Z',
  fits: [row],
  fits_total: 1,
  does_not_fit: [],
  does_not_fit_total: 0,
  without_sample_spools: 0,
};

/** The planner is on the recording's clock, long before the device's. */
const PAGE = {
  now: '2026-01-15T17:00:00Z',
  // The plan puts both into slot 3, later.
  spools: [
    { spool: spool('black-c', 'Black C'), slot: 3, free_g: '14.00' },
    { spool: spool('white-a', 'White A'), slot: 1, free_g: '200.00' },
  ],
};

const SLOTS = {
  slots: [
    {
      slot_kind: 'feeder',
      channel: 1,
      content: 'spool',
      spool: { id: 'white-a', label: 'White A' },
    },
    { slot_kind: 'feeder', channel: 2, content: 'unknown', spool: null },
    { slot_kind: 'feeder', channel: 3, content: 'spool', spool: { id: 'red', label: 'Red B' } },
    { slot_kind: 'feeder', channel: 4, content: 'empty', spool: null },
  ],
};

describe('StartNowPage', () => {
  let fixture: ComponentFixture<StartNowPage>;

  beforeEach(async () => {
    vi.useFakeTimers();

    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        { provide: FORM_SURFACES, useExisting: Surfaces },
      ],
    });

    const http = TestBed.inject(HttpTestingController);

    fixture = TestBed.createComponent(StartNowPage);
    fixture.detectChanges();

    for (const request of http.match(() => true)) {
      const url = request.request.url;

      request.flush(url.endsWith('slots') ? SLOTS : url.endsWith('page') ? PAGE : VIEW);
    }

    await vi.advanceTimersByTimeAsync(600);
    fixture.detectChanges();
  });

  afterEach(() => {
    fixture.destroy();
    vi.useRealTimers();
  });

  const words = () => (fixture.nativeElement as HTMLElement).textContent!.replace(/\s+/g, ' ');

  it('lists what is in the slots now, not where the plan puts a spool', () => {
    expect(words()).toContain('White A Slot 1, 200 g free');
    expect(words()).toContain('Unknown Slot 2');
    expect(words()).toContain('Empty Slot 4');
    expect(words()).not.toContain('Black C');
  });

  it('never lets a plate fit plainly without its waste or its shape check', () => {
    expect(words()).toContain('Fits without colour-change waste');
    expect(words()).toContain('Shape not checked');
  });

  it('reads today and tomorrow on the planner’s clock', () => {
    expect(words()).toContain('tomorrow');
  });
});
