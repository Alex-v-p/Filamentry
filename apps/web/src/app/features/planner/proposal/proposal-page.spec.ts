import { HttpTestingController } from '@angular/common/http/testing';
import { Component, Provider } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter, Router, RouterOutlet, withComponentInputBinding } from '@angular/router';

import { libraryLinks } from '../../library/data/library-links';
import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import {
  answer,
  button,
  loseAnswer,
  press,
  setUpOrganise,
  toastText,
} from '../../library/select/organise-testing';
import { ProposalPage } from './proposal-page';
import type { ProposalView } from './words';

@Component({ selector: 'app-test-host', imports: [RouterOutlet], template: '<router-outlet />' })
class Host {}

@Component({ selector: 'app-test-plan', template: 'the plan' })
class Plan {}

const PROPOSAL = '/api/v1/planner/proposals/p1';
const ACCEPT = `${PROPOSAL}/accept`;

const totals = {
  plates_planned: 2,
  plates_total: 2,
  reserved_g: '64',
  print_s: 7200,
  swap_s: 900,
  waiting_s: 0,
  visits: 1,
  night_ends: 0,
  spool_loads: 1,
  last_print_ends_at: '2026-01-19T08:49:00Z',
  off_bed_at: '2026-01-19T17:00:00Z',
  fastest_ends_at: null,
  fastest_visits: null,
};

function proposal(changes: Partial<ProposalView> = {}): ProposalView {
  return {
    plan_id: 'p1',
    state: 'proposal',
    newest_plan_id: 'p1',
    layout: 'first_plan',
    title: 'First plan',
    cause: 'First plan',
    causes: [],
    headline: 'The last print ends Monday at 09:49',
    why: [],
    made_at: '2026-01-15T16:40:00Z',
    basis: 'basis-1',
    changed: [],
    accepted_elsewhere: false,
    can_accept: true,
    has_accepted_plan: false,
    is_proven: true,
    is_demo: false,
    totals,
    totals_before: null,
    ends_later_s: null,
    late_s: null,
    rows: [],
    days: [],
    visits: [],
    rows_before: [],
    days_before: [],
    moves: [],
    projects: [],
    notes: [],
    about: null,
    about_left_out: null,
    no_usable_spool: null,
    shortages: [],
    smallest_changes: [],
    night_switches: null,
    printed_before: [],
    ...changes,
  };
}

describe('ProposalPage', () => {
  let http: HttpTestingController;

  async function open(view: ProposalView): Promise<void> {
    const fixture = TestBed.createComponent(Host);

    document.body.append(fixture.nativeElement);
    await TestBed.inject(Router).navigateByUrl('/planner/proposal/p1');
    await answer(http, PROPOSAL, view);
  }

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise([
      provideRouter(
        [
          { path: 'planner', component: Plan },
          { path: 'planner/proposal/:id', component: ProposalPage },
        ],
        withComponentInputBinding(),
      ) as unknown as Provider,
    ]);
  });

  afterEach(cleanUpPage);

  it('accepts once, with what the owner saw, and offers Undo', async () => {
    await open(proposal());

    button('Use this schedule').click();
    button('Use this schedule').click();
    await settle();

    const [request, ...more] = http.match(ACCEPT);

    expect(more).toEqual([]);
    expect(request.request.body).toEqual({
      basis: 'basis-1',
      feasible_only: true,
      override_tokens: [],
      printed_before: [],
    });

    request.flush({ event_id: 'event-1', reserved_g: '64' });
    await settle();

    expect(TestBed.inject(Router).url).toBe('/planner');
    expect(toastText()).toContain('Plan accepted, 64 g reserved');
  });

  it('shows the year beside a plan of another clock, and no difference', async () => {
    await open(
      proposal({
        causes: [{ code: 'calculated_again', facts: { compares_two_clocks: true } }],
        totals_before: { ...totals, off_bed_at: '2026-12-28T17:00:00Z' },
        why: ['The times of the two plans aren’t compared.'],
      }),
    );

    const text = document.body.textContent;

    expect(text).toContain('Mon 28 Dec 2026, 18:00');
    expect(text).toContain('Mon 19 Jan 2026, 18:00');
    expect(text).not.toMatch(/\d (h|min) (earlier|later)/);
  });

  it('looks up an accept without an answer and never sends it again', async () => {
    await open(proposal());

    button('Use this schedule').click();
    await loseAnswer(http, ACCEPT);

    expect(toastText()).toContain('No answer about accepting the plan. It may have worked.');
    expect((button('Use this schedule') as HTMLButtonElement).disabled).toBe(true);

    await press('Check again');
    http
      .expectOne((request) => request.url.endsWith('/outcome'))
      .flush({ state: 'done', result: { event_id: 'event-1', reserved_g: '64' } });
    await settle();

    http.expectNone(ACCEPT);
    expect(toastText()).toContain('Plan accepted');
  });

  it('can’t accept a proposal that got old, and offers to calculate again', async () => {
    await open(proposal({ changed: ['weight'], can_accept: false }));

    expect(() => button('Use this schedule')).toThrow();

    await press('Calculate again');

    const request = http.expectOne('/api/v1/planner/calculations');

    expect(request.request.body).toEqual({ cause: 'calculated_again', proposal_id: 'p1' });
  });

  it('uses the schedule in one tap and leaves previous pieces unassigned', async () => {
    const question = {
      project_id: 'box',
      project_name: 'Box',
      revision_id: 'r1',
      part_name: 'Frame',
      revision_label: 'a',
      is_in_use: true,
      pieces: 1,
    };

    await open(proposal({ printed_before: [question] }));
    await press('Use this schedule');

    const request = http.expectOne(ACCEPT);

    expect(request.request.body.printed_before).toEqual([]);
    expect(request.request.body.feasible_only).toBe(true);
  });

  it('stores a smallest change and then calculates again, without reserving', async () => {
    const leaveOut = { kind: 'left_out' as const, run_id: 'run-12', is_left_out: true };

    await open(
      proposal({
        layout: 'does_not_fit',
        can_accept: false,
        has_accepted_plan: true,
        smallest_changes: [
          {
            kind: 'leave_out',
            plates: [],
            channel: null,
            spool: null,
            colour_name: null,
            minimum_g: null,
            deadline_at: null,
            project_id: null,
            changes: [leaveOut],
            totals: null,
            ends_later_s: null,
            plates_added: [],
          },
        ],
      }),
    );

    await press('Use this schedule');
    expect(document.querySelector('app-submit-summary')?.textContent).toContain(
      'This plate is still waiting. There’s nothing new to schedule.',
    );
    http.expectNone(ACCEPT);

    await press('Leave the plate out');

    const saved = http.expectOne('/api/v1/planner/draft');

    expect(saved.request.body).toEqual({ changes: [leaveOut] });

    saved.flush({ version: 2, count: 1, changes: [] });
    await settle();

    http.expectOne('/api/v1/planner/calculations');
    http.expectNone(ACCEPT);
  });

  // The server sends neither of these two with a change for the draft.
  const bare = {
    channel: null,
    spool: null,
    colour_name: null,
    minimum_g: null,
    deadline_at: null,
    project_id: null,
    changes: [],
    totals: null,
    ends_later_s: null,
    plates_added: [],
  };

  const frame = {
    run_id: 'run-12',
    plate_id: 'plate-12',
    project_id: 'box',
    project_name: 'Box',
    number: '12',
    name: 'Frame',
    part_names: [],
    copy_number: 1,
    has_copies: false,
    try_number: 1,
    is_demo: false,
  };

  it('leaves the blocked plates for later when the rest prints first', async () => {
    await open(
      proposal({
        layout: 'spool_too_small',
        can_accept: false,
        smallest_changes: [{ ...bare, kind: 'print_rest_first', plates: [frame] }],
      }),
    );

    await press('See this plan');

    const saved = http.expectOne('/api/v1/planner/draft');

    expect(saved.request.body).toEqual({
      changes: [{ kind: 'left_out', run_id: 'run-12', is_left_out: true }],
    });

    saved.flush({ version: 2, count: 1, changes: [] });
    await settle();

    http.expectOne('/api/v1/planner/calculations');
  });

  it('links a plate to split to adding its sliced files', async () => {
    const before = libraryLinks.addModel;
    libraryLinks.addModel = '/add';

    try {
      await open(
        proposal({
          layout: 'spool_too_small',
          can_accept: false,
          smallest_changes: [{ ...bare, kind: 'split_plate', plates: [frame] }],
        }),
      );

      const link = [...document.querySelectorAll('a')].find(
        (one) => one.textContent?.trim() === 'Add sliced files',
      );

      expect(link?.getAttribute('href')).toBe('/add');
    } finally {
      libraryLinks.addModel = before;
    }
  });
});
