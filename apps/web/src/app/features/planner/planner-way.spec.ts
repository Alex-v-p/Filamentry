/**
 * The whole way of the owner over the joined pages: add a model, what to print, calculate, accept,
 * the timeline, the menu of a plate, and "Mark as started". A pretend server answers by address.
 */
import { HttpTestingController, TestRequest } from '@angular/common/http/testing';
import { Component, Provider } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, RouterOutlet, provideRouter, withComponentInputBinding } from '@angular/router';

import { FORM_SURFACES } from '../../shared/ui/forms';
import { Surfaces } from '../../shared/ui/surface';
import { cleanUpPage, settle } from '../../shared/ui/surface/surface-testing';
import { button, press, setUpOrganise } from '../library/select/organise-testing';
import { plannerRoutes } from './planner.routes';

@Component({ selector: 'app-test-host', imports: [RouterOutlet], template: '<router-outlet />' })
class Host {}

const PLANNER = '/api/v1/planner';

const PLATE = {
  run_id: 'run-1',
  plate_id: 'plate-1',
  project_id: 'box',
  project_name: 'Fan guard',
  model_id: 'guard',
  number: '01',
  name: 'Guard',
  part_names: [],
  copy_number: 1,
  has_copies: false,
  try_number: 1,
  is_demo: false,
};

const SPOOL = { spool_id: 'black', label: 'Black C', code: 'B-06', colour_hex: '#111111' };

const QUEUED = {
  item_id: 'box',
  project_id: 'box',
  run_ids: ['run-1'],
  missing_part_ids: [],
  state: 'queued',
  reasons: [],
  version: 1,
};

const TOTALS = {
  plates_planned: 1,
  plates_total: 1,
  reserved_g: '30',
  print_s: 7200,
  swap_s: 900,
  waiting_s: 0,
  visits: 1,
  night_ends: 0,
  spool_loads: 1,
  last_print_ends_at: '2026-01-15T20:00:00Z',
  off_bed_at: '2026-01-15T20:15:00Z',
  fastest_ends_at: null,
  fastest_visits: null,
};

const DAYS = [
  {
    day: '2026-01-15',
    swap_hours: [{ from_at: '2026-01-15T17:00:00Z', until_at: '2026-01-15T22:00:00Z' }],
  },
];

const row = (hasStarted: boolean) => ({
  plate: PLATE,
  place: 1,
  status: hasStarted ? 'printing' : 'planned',
  progress_pct: null,
  good_pieces: null,
  pieces: null,
  lines: [
    {
      channel: 1,
      material: 'PETG',
      colour_name: 'Black',
      colour_hex: '#111111',
      spool: SPOOL,
      slot: 3,
      slot_is_loaded: false,
      slot_is_unknown: false,
      takes_out: null,
      reserved_g: '30',
      needed_g: '30',
      estimate_g: '25.00',
      estimate_state: 'current',
      grams_unknown: false,
    },
  ],
  duration_s: 7200,
  times: {
    starts_at: '2026-01-15T18:00:00Z',
    ends_at: '2026-01-15T20:00:00Z',
    off_bed_at: '2026-01-15T20:15:00Z',
    start_is_tentative: false,
    end_is_tentative: false,
  },
  left_out: null,
  short: null,
  waste_missing: false,
  shape_not_checked: false,
  is_placeholder: false,
  is_pinned: false,
  is_optional: false,
  overnight: 'as_rules',
  waits_for_fit_of: null,
  attempt_id: hasStarted ? 'attempt-1' : null,
  is_in_accepted_plan: true,
  has_started: hasStarted,
});

const PROPOSAL = {
  plan_id: 'p1',
  state: 'proposal',
  newest_plan_id: 'p1',
  layout: 'first_plan',
  title: 'First plan',
  cause: 'First plan',
  causes: [],
  headline: 'The last print ends today at 21:00',
  why: [],
  made_at: '2026-01-15T17:16:00Z',
  basis: 'basis-1',
  changed: [],
  accepted_elsewhere: false,
  can_accept: true,
  has_accepted_plan: false,
  is_proven: true,
  is_demo: false,
  totals: TOTALS,
  totals_before: null,
  ends_later_s: null,
  late_s: null,
  rows: [row(false)],
  days: DAYS,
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
};

/** What the server remembers, and how it answers. */
class PretendServer {
  isAdded = false;

  isAccepted = false;

  hasStarted = false;

  showQueue = false;

  /** Every change that was asked for, as "POST /planner/projects". */
  readonly changes: string[] = [];

  answerTo(request: TestRequest): unknown {
    const { method, url } = request.request;
    const path = url.replace(PLANNER, '');

    if (method === 'POST' && url === '/api/v1/printer/attempts/draft-form') {
      expect(request.request.body.planned_run_id).toBe('run-1');
      return { basis: 'draft', parts: [{ copies: 4 }], lines: [{ spool: null, estimate_g: '25' }] };
    }

    if (method !== 'GET') {
      this.changes.push(`${method} ${url}`);
    }

    switch (`${method} ${path}`) {
      case 'GET /add/models':
        return this.modelsToAdd();
      case 'POST /projects':
        this.isAdded = true;

        // As with an accepted plan of another project: the page goes to the planner.
        return { project_ids: ['box'], has_accepted_plan: true };
      case 'POST /queue':
        expect(request.request.body).toEqual({
          model_id: 'guard',
          sets: 1,
          mode: 'reuse',
          priority: 'normal',
        });
        this.isAdded = true;
        this.showQueue = true;
        return QUEUED;
      case 'GET /queue':
        return this.showQueue ? [QUEUED] : [];
      case 'GET /queue/forecast':
        return this.showQueue
          ? {
              basis: 'one',
              next_run_id: 'run-1',
              ready: 1,
              waiting: 0,
              rows: [
                {
                  item_id: 'box',
                  run_id: 'run-1',
                  state: 'ready',
                  reasons: [],
                  duration_s: 7200,
                  starts_at: null,
                  estimate_g: '25',
                  reserved_g: this.isAccepted ? '30' : null,
                },
              ],
            }
          : { basis: 'one', next_run_id: null, ready: 0, waiting: 0, rows: [] };
      case 'GET /plates/run-1/spools':
        return { plates: [PLATE], groups: [] };
      case 'GET /api/v1/imports/plates/plate-1':
        return { contents_known: true, contents: [{ copies: 4 }] };
      case 'GET /plan/remove':
        return {
          plan_id: 'p1',
          freed: [{ spool: SPOOL, grams: '30' }],
          freed_g: '30',
          kept: [],
          kept_g: '0',
          kept_for: [],
          still_in_use: [],
        };
      case 'POST /plan/remove':
        this.isAccepted = false;
        return { freed_g: '30', kept_g: '0', has_open_project: true };
      case 'GET /page':
        return this.page();
      case 'GET /items':
        return { items: this.isAdded ? [ITEM] : [], total: this.isAdded ? 1 : 0 };
      case 'GET /edit':
        return EDIT;
      case 'POST /calculations':
        return {
          calculation_id: 'c1',
          kind: 'plan',
          state: 'done',
          used_s: 1,
          limit_s: 60,
          outcome: 'new_plan',
          proposal_id: 'p1',
          is_proven: true,
          draft_was_saved: false,
          no_plan: null,
          nights: null,
          replaced_by: null,
        };
      case 'GET /proposals/p1':
        return { ...PROPOSAL, state: this.isAccepted ? 'accepted' : 'proposal' };
      case 'POST /proposals/p1/accept':
        this.isAccepted = true;

        return { event_id: 'event-1', reserved_g: '30' };
      case 'GET /plates':
        return { items: [row(this.hasStarted)], total: 1, counts: {} };
      case 'GET /settings':
        return null;
      case 'GET /draft':
        return { version: 1, count: 0, changes: [] };
      case 'GET /runs/run-1/started':
        return {
          plate: PLATE,
          can_start: true,
          why_not: null,
          busy_with: null,
          earliest_at: null,
          now: '2026-01-15T18:05:00Z',
          open_fit_check: null,
          spools: [{ channel: 1, spool: SPOOL, slot: 3, is_planned: true }],
          duration_s: 7200,
        };
      case 'POST /runs/run-1/record':
        expect(request.request.body.action).toBe('started');
        this.hasStarted = true;

        return { id: 'attempt-1', undo_id: 'event-2' };
      default:
        throw new Error(`Nothing answers ${method} ${url}`);
    }
  }

  private modelsToAdd() {
    const model = {
      model_id: 'guard',
      name: 'Fan guard',
      is_demo: false,
      is_in_plan: false,
      has_several_parts: false,
      plates: 1,
      can_be_added: true,
      why_not: null,
      grams: '25.00',
      duration_s: 7200,
      estimate_state: 'current',
      fits: 'fits',
      spool: null,
      added_at: '2026-01-15T17:00:00Z',
    };

    return {
      items: [model],
      total: 1,
      limit: 24,
      offset: 0,
      all: 1,
      has_estimate: 1,
      fits_filament: 1,
    };
  }

  private page() {
    const nothing = {
      now: '2026-01-15T17:16:00Z',
      calculation_id: null,
      open_proposal_id: null,
      left_out: 0,
      totals: null,
    };

    if (!this.isAccepted) {
      return { ...nothing, state: this.isAdded ? 'nothing_planned' : 'first_use' };
    }

    return {
      ...nothing,
      state: 'plan',
      title: 'Fan guard',
      plan: { accepted_at: '2026-01-15T17:16:00Z' },
      headline: null,
      panel: null,
      running: null,
      totals: TOTALS,
      days: DAYS,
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
    };
  }
}

const ITEM = {
  project_id: 'box',
  version: 1,
  model_id: 'guard',
  model_name: 'Fan guard',
  sets: 1,
  added_at: '2026-01-15T17:00:00Z',
  state: 'open',
  closed_at: null,
  prints_total: 1,
  prints_waiting: 1,
  plates: [],
  progress: { is_printing: false, has_print_to_confirm: false, holds_filament: false },
};

const EDIT = {
  draft_version: 1,
  has_changes: true,
  can_calculate: true,
  projects: [
    {
      project_id: 'box',
      model_id: 'guard',
      name: 'Fan guard',
      has_several_parts: false,
      sets: 1,
      is_demo: false,
      deadline_at: null,
      when_late: null,
      colours: [],
      needed: { plates: 1, grams: '25.00', duration_s: 7200, without: [] },
      with_optional: null,
      plates: [
        {
          plate_id: 'plate-1',
          number: '01',
          name: 'Guard',
          part_names: [],
          run_ids: ['run-1'],
          status: null,
          can_be_changed: true,
          can_be_removed: false,
          copies: 1,
          fewest_copies: 0,
          is_optional: false,
          overnight: 'as_rules',
          never_overnight_is_possible: true,
          after_plate_ids: [],
          can_go_after: [],
          waits_for_fit_of: [],
          has_fit_check: false,
          is_left_out: false,
          pinned_places: [],
          lines: [],
          duration_s: 7200,
          waste_missing: false,
        },
      ],
    },
  ],
};

// "Mark as started" and "What can I start now?" say who starts it: the owner.
const LOOKS_LIKE_STARTING =
  /^(start|print|resume|pause|stop|cancel print|send|upload|heat|preheat|load|unload|run)\b/i;

/** Every button, link and menu entry on screen. */
function controls(): string[] {
  return [...document.querySelectorAll('button, a, [role=menuitem]')]
    .map((one) => (one.getAttribute('aria-label') ?? one.textContent ?? '').trim())
    .filter(Boolean);
}

describe('The way from a model to a started print', () => {
  let http: HttpTestingController;
  let server: PretendServer;

  beforeEach(async () => {
    sessionStorage.clear();
    TestBed.configureTestingModule({
      providers: [{ provide: FORM_SURFACES, useExisting: Surfaces }],
    });
    http = await setUpOrganise([
      provideRouter(
        [{ path: 'planner', children: plannerRoutes }],
        withComponentInputBinding(),
      ) as unknown as Provider,
    ]);
    server = new PretendServer();
    document.body.append(TestBed.createComponent(Host).nativeElement);
  });

  afterEach(cleanUpPage);

  /** Answers until nothing is asked any more, then checks what the page offers. */
  async function answerAll(): Promise<void> {
    let quietRounds = 0;

    // A page is loaded only when it is opened, so one quiet moment doesn't mean that all is there.
    while (quietRounds < 3) {
      await settle();
      await new Promise((resolve) => setTimeout(resolve, 10));

      const requests = http.match(() => true).filter((request) => !request.cancelled);
      const isOpening = TestBed.inject(Router).currentNavigation() !== null;

      for (const request of requests) {
        request.flush(server.answerTo(request) as object);
      }

      quietRounds = requests.length === 0 && !isOpening ? quietRounds + 1 : 0;
    }

    expect(controls().filter((text) => LOOKS_LIKE_STARTING.test(text))).toEqual([]);
  }

  async function choose(text: string): Promise<void> {
    await press(text);
    await answerAll();
  }

  const address = () => TestBed.inject(Router).url;

  const text = () => document.body.textContent ?? '';

  it('removes a schedule in two taps, keeping the queued plate and its estimate', async () => {
    server.showQueue = server.isAccepted = server.isAdded = true;
    await TestBed.inject(Router).navigateByUrl('/planner');
    await answerAll();
    expect(text()).toContain('30 g held');
    expect(text()).toContain('4 good pieces');
    await choose('Remove schedule');
    expect(server.changes).toEqual([]);
    await choose('Remove');
    expect(server.changes).toEqual(['POST /api/v1/planner/plan/remove']);
    expect(text()).not.toContain('30 g held');
    expect(text()).toContain('≈25 g');
    expect(text()).toContain('Guard');
  });

  it('adds a checked model once and opens the queue without making a schedule', async () => {
    await TestBed.inject(Router).navigateByUrl('/planner');
    await answerAll();
    await choose('Choose models');
    document.querySelector<HTMLInputElement>('input[type=checkbox]')!.click();
    await settle();
    expect(server.changes).toEqual([]);

    await choose('Add 1 model');
    expect(text()).toContain('In your queue');
    await choose('View queue');

    expect(address()).toBe('/planner/edit');
    expect(text()).toContain('Fan guard');
    expect(text()).toContain('Guard');
    expect(server.changes).toEqual([`POST ${PLANNER}/queue`]);
  });

  it('adds with details, calculates, accepts, and writes down the start', async () => {
    await TestBed.inject(Router).navigateByUrl('/planner');
    await answerAll();
    await choose('Choose models');

    expect(address()).toBe('/planner/add');

    document.querySelector<HTMLInputElement>('input[type=checkbox]')!.click();
    await settle();
    await choose('Add with details');

    expect(address()).toBe('/planner');
    expect(text()).toContain('Fan guard');

    await choose('What to print');

    expect(address()).toBe('/planner/edit');
    expect(text()).toContain('Guard');

    await choose('See the new plan');

    expect(address()).toBe('/planner/proposal/p1');
    expect(text()).toContain('Filamentry never starts a print.');
    expect(server.isAccepted).toBe(false);

    await choose('Use this schedule');

    // The accepted plan: its timeline and its plates, with the reserved grams.
    expect(address()).toBe('/planner');
    expect(document.querySelector('app-day-timeline')).not.toBeNull();
    expect(document.querySelector('app-plate-table')?.textContent).toContain('Black C B-06');
    expect(document.querySelector('app-plate-table')?.textContent).toContain('30 g');

    button('Change plan').click();
    await answerAll();

    expect(controls().join(' ')).toContain('Remove this plan');

    document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    await settle();

    document.querySelector<HTMLButtonElement>('[aria-label="Options for 01 Guard"]')!.click();
    await answerAll();
    await choose('Mark as started');

    expect(text()).toContain('Filamentry never starts a print. Say when you started it.');

    const [marks] = [...document.querySelectorAll<HTMLButtonElement>('button')].filter(
      (one) => one.textContent?.trim() === 'Mark as started',
    );

    marks.click();
    await answerAll();

    expect(document.querySelector('app-plate-table')?.textContent).toContain('Printing');

    // Nothing else was asked for: only the app's own planning and its record of the print.
    expect(server.changes).toEqual([
      `POST ${PLANNER}/projects`,
      `POST ${PLANNER}/calculations`,
      `POST ${PLANNER}/proposals/p1/accept`,
      `POST ${PLANNER}/runs/run-1/record`,
    ]);
  });
});
