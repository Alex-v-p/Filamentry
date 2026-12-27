import { HttpTestingController } from '@angular/common/http/testing';
import { Injector, runInInjectionContext } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';

import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { answer, setUpOrganise } from '../../library/select/organise-testing';
import { CALCULATION_POLL_MS } from '../data/planner-store';
import { PlanCalculation } from './calculation';

const START = '/api/v1/planner/calculations';
const ONE = `${START}/c1`;

const view = (changes: object = {}) => ({
  calculation_id: 'c1',
  kind: 'proposal',
  state: 'running',
  used_s: 1,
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

describe('PlanCalculation', () => {
  let http: HttpTestingController;
  let calculation: PlanCalculation;

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise([PlanCalculation]);
    calculation = TestBed.inject(PlanCalculation);
  });

  afterEach(cleanUpPage);

  const nextPoll = async () => {
    await new Promise((resolve) => setTimeout(resolve, CALCULATION_POLL_MS + 50));
    await settle();
  };

  it('asks until it is done and opens the new plan', async () => {
    const router = TestBed.inject(Router);
    const opened = vi.spyOn(router, 'navigateByUrl').mockResolvedValue(true);

    calculation.start({ cause: 'calculated_again' });
    await answer(http, START, view());

    expect(calculation.busy()).toBe(true);

    await nextPoll();
    await answer(http, ONE, view({ state: 'done', outcome: 'new_plan', proposal_id: 'p2' }));

    expect(opened).toHaveBeenCalledWith('/planner/proposal/p2');
    expect(calculation.ended()).toBeNull();
  });

  it('keeps an end without a plan for the page to say', async () => {
    calculation.start({ cause: 'calculated_again' });
    await answer(http, START, view({ state: 'done', outcome: 'time_was_up' }));

    expect(calculation.ended()?.outcome).toBe('time_was_up');
  });
});
