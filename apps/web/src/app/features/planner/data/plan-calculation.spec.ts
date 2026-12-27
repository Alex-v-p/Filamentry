import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';

import { AskedCalculations } from './asked-calculations';
import { PlanCalculation } from './plan-calculation';
import { CALCULATION_POLL_MS } from './planner-store';

const START = '/api/v1/planner/calculations';

const busy = (id: string) => ({ calculation_id: id, state: 'running', used_s: 1, limit_s: 60 });

describe('PlanCalculation', () => {
  let http: HttpTestingController;
  let calculation: PlanCalculation;

  beforeEach(() => {
    vi.useFakeTimers();
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        PlanCalculation,
      ],
    });
    http = TestBed.inject(HttpTestingController);
    calculation = TestBed.inject(PlanCalculation);
  });

  afterEach(() => vi.useRealTimers());

  async function start(id: string): Promise<void> {
    calculation.start('calculated_again');
    http.expectOne(START).flush(busy(id));
    await vi.advanceTimersByTimeAsync(0);
  }

  it('goes on following the newer one when an answer about the older one is late', async () => {
    await start('a');
    await vi.advanceTimersByTimeAsync(CALCULATION_POLL_MS);

    const late = http.expectOne(`${START}/a`);

    await start('b');

    if (!late.cancelled) {
      late.flush({ ...busy('a'), state: 'replaced', replaced_by: 'b' });
    }

    await vi.advanceTimersByTimeAsync(0);

    expect(calculation.busy()?.calculation_id).toBe('b');

    await vi.advanceTimersByTimeAsync(CALCULATION_POLL_MS);
    http.expectOne(`${START}/b`).flush({
      calculation_id: 'b',
      state: 'done',
      outcome: 'time_was_up',
      proposal_id: null,
    });

    expect(calculation.busy()).toBeNull();
    expect(calculation.notice()).not.toBeNull();
  });

  it('opens the proposal of a calculation that a menu asked for', async () => {
    const navigate = vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);

    TestBed.inject(AskedCalculations).ask('m');
    TestBed.tick();
    http.expectOne(`${START}/m`).flush({
      calculation_id: 'm',
      state: 'done',
      outcome: 'new_plan',
      proposal_id: 'p1',
    });

    expect(navigate).toHaveBeenCalledWith('/planner/proposal/p1');
  });
});
