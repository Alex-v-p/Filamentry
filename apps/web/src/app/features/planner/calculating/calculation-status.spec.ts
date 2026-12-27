import { HttpTestingController } from '@angular/common/http/testing';
import { Provider } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { answer, button, press, setUpOrganise } from '../../library/select/organise-testing';
import { PlanCalculation } from './calculation';
import { CalculationStatus } from './calculation-status';

const START = '/api/v1/planner/calculations';

const broken = (changes: object) => ({
  rule: 'deadline',
  plate: { run_id: 'run-7', project_id: 'box', name: 'Lower panel' },
  needed_s: null,
  available_s: null,
  deadline_at: '2026-01-18T22:00:00Z',
  earliest_at: '2026-01-19T08:49:00Z',
  earliest_is_proven: true,
  place: null,
  possible_place: null,
  ...changes,
});

describe('CalculationStatus without a possible plan', () => {
  let http: HttpTestingController;

  async function open(changes: object): Promise<void> {
    const fixture = TestBed.createComponent(CalculationStatus);

    document.body.append(fixture.nativeElement);
    TestBed.inject(PlanCalculation).start({ cause: 'calculated_again' });
    await answer(http, START, {
      calculation_id: 'c1',
      state: 'done',
      outcome: 'no_plan',
      no_plan: { broken: [broken(changes)] },
    });
  }

  async function expectDraftThenCalculation(change: object): Promise<void> {
    const saved = http.expectOne('/api/v1/planner/draft');

    expect(saved.request.body).toEqual({ changes: [change] });

    saved.flush({ version: 2, count: 1, changes: [] });
    await settle();

    http.expectOne(START);
  }

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise([PlanCalculation, provideRouter([]) as unknown as Provider]);
  });

  afterEach(cleanUpPage);

  it('moves the deadline to the earliest end', async () => {
    await open({});

    expect(button('Move deadline to Mon 19 Jan, 09:49').classList).toContain('pri');

    await press('Move deadline to Mon 19 Jan, 09:49');
    await expectDraftThenCalculation({
      kind: 'deadline',
      project_id: 'box',
      deadline_at: '2026-01-19T08:49:00Z',
      when_late: 'do_not_plan',
    });
  });

  it('leaves the plate for later', async () => {
    await open({ leave_out: { run_id: 'run-11', project_id: 'box', name: 'Upper panel' } });
    await press('Leave Upper panel for later');
    await expectDraftThenCalculation({ kind: 'left_out', run_id: 'run-11', is_left_out: true });
  });

  it('offers no plate to leave out when no single one meets the deadline', async () => {
    await open({ leave_out: null });

    expect(document.body.textContent).toContain('Move deadline to');
    expect(document.body.textContent).not.toContain('for later');
  });

  it('offers to leave a plate out that breaks the hours', async () => {
    await open({ rule: 'no_overnight', deadline_at: null, earliest_at: null });

    expect(document.body.textContent).not.toContain('Move deadline');

    await press('Leave it out');
    await expectDraftThenCalculation({ kind: 'left_out', run_id: 'run-7', is_left_out: true });
  });
});
