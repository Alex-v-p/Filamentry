import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideHttpClient } from '@angular/common/http';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { of } from 'rxjs';

import { CalculationRun, CalculationView } from './calculation-run';

const view = (changes: Partial<CalculationView>): CalculationView => ({
  calculation_id: 'first',
  kind: 'proposal',
  state: 'running',
  used_s: 0,
  limit_s: 60,
  outcome: null,
  proposal_id: null,
  is_proven: null,
  draft_was_saved: false,
  no_plan: null,
  nights: null,
  replaced_by: null,
  ...changes,
});

describe('CalculationRun', () => {
  let http: HttpTestingController;
  let run: CalculationRun;

  beforeEach(() => {
    vi.useFakeTimers();

    TestBed.configureTestingModule({
      providers: [
        CalculationRun,
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
      ],
    });

    http = TestBed.inject(HttpTestingController);
    run = TestBed.inject(CalculationRun);
  });

  afterEach(() => vi.useRealTimers());

  it('asks every second and opens the proposal', async () => {
    const open = vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);

    run.start(() => of(view({})));
    await vi.advanceTimersByTimeAsync(1000);
    http
      .expectOne('/api/v1/planner/calculations/first')
      .flush(view({ state: 'done', outcome: 'new_plan', proposal_id: 'plan-2' }));

    expect(run.busy()).toBe(false);
    expect(open).toHaveBeenCalledWith('/planner/proposal/plan-2');
  });
});
