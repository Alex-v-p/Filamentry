import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { NightsPage } from './nights-page';

const column = {
  choice: 'fastest',
  switches: {},
  is_accepted_plan: false,
  totals: { last_print_ends_at: null, off_bed_at: null, visits: 1, night_ends: 0 },
  nights_printing: 0,
  exceptions: [],
  days: [],
  rows: [],
  no_plan: null,
  time_was_up: false,
};

describe('NightsPage', () => {
  afterEach(() => {
    history.replaceState(null, '');
    vi.useRealTimers();
  });

  it('offers no column that was made with rules that aren’t saved', async () => {
    vi.useFakeTimers();
    history.replaceState({ settings: {}, isUnsaved: true }, '');
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });

    const http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(NightsPage);

    fixture.detectChanges();
    http.expectOne('/api/v1/planner/nights').flush({
      calculation_id: 'calculation',
      kind: 'nights',
      state: 'done',
      nights: { headline: 'Three plans', plans: [column] },
    });
    await vi.advanceTimersByTimeAsync(600);
    fixture.detectChanges();

    const element = fixture.nativeElement as HTMLElement;
    const choose = [...element.querySelectorAll('button')].find(
      (one) => one.textContent!.trim() === 'See this plan',
    )!;

    expect(choose.getAttribute('aria-disabled')).toBe('true');
    expect(element.textContent).toContain('rules you haven’t saved');
    fixture.destroy();
  });
});
