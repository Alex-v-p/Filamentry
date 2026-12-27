import { Provider } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter, Router } from '@angular/router';

import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { answer, press, setUpOrganise } from '../../library/select/organise-testing';
import { RiskPage } from './risk-page';

const RISK = '/api/v1/planner/risk';

describe('RiskPage', () => {
  afterEach(cleanUpPage);

  it('keeps the plan and goes back to the planner', async () => {
    sessionStorage.clear();

    const http = await setUpOrganise([provideRouter([]) as unknown as Provider]);
    const opened = vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);
    const fixture = TestBed.createComponent(RiskPage);

    document.body.append(fixture.nativeElement);
    await settle();
    await answer(http, RISK, {
      plate: { run_id: 'run-6', name: 'Upper panel', has_copies: false, try_number: 1 },
      lines: [],
      starts_at: '2026-01-18T21:39:00Z',
      shortages: [],
      choices: [],
      is_kept: false,
    });

    await press('Keep the plan');
    http.expectOne('/api/v1/planner/runs/run-6/keep-risk').flush({ event_id: null });
    await settle();

    expect(opened).toHaveBeenCalledWith('/planner');
  });
});
