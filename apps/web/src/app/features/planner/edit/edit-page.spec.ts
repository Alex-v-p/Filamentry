import { HttpTestingController } from '@angular/common/http/testing';
import { signal } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';

import { Clock } from '../../../core/format/clock';
import { FORM_SURFACES } from '../../../shared/ui/forms/pickers/form-surfaces';
import { Surfaces } from '../../../shared/ui/surface';
import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { answer, button, press, setUpOrganise } from '../../library/select/organise-testing';
import { EditPage } from './edit-page';
import { startedText } from './plate-words';

const EDIT = '/api/v1/planner/edit';
const PLAN = '/api/v1/planner/page';
const DRAFT = '/api/v1/planner/draft';

const TOTALS = { plates: 0, grams: null, duration_s: null, without: [] };

const VIEW = {
  draft_version: 1,
  has_changes: false,
  can_calculate: false,
  projects: [
    {
      project_id: 'p1',
      model_id: 'guard',
      name: 'Fan guard',
      has_several_parts: false,
      sets: 1,
      is_demo: false,
      deadline_at: null,
      when_late: null,
      colours: [],
      needed: TOTALS,
      with_optional: null,
      plates: [
        {
          plate_id: 'a',
          number: '01',
          name: 'Guard',
          part_names: [],
          run_ids: ['r1'],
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
          duration_s: null,
          waste_missing: false,
        },
      ],
    },
  ],
};

describe('EditPage', () => {
  let http: HttpTestingController;
  let fixture: ComponentFixture<EditPage>;

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise([{ provide: FORM_SURFACES, useExisting: Surfaces }]);
    fixture = TestBed.createComponent(EditPage);
    document.querySelector('main')!.append(fixture.nativeElement);
    await answer(http, EDIT, VIEW);
  });

  afterEach(cleanUpPage);

  it('says what is missing, and has nothing to discard or calculate yet', async () => {
    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';

    expect(text).toContain('1 plate');
    expect(text).toContain('No estimate');
    expect(button('Last print done by: no deadline')).toBeTruthy();
    expect(text).toContain('Nothing changed yet');
    expect(button('Discard changes').getAttribute('aria-disabled')).toBe('true');
    // Quick rule 4 keeps the main action active and explains the missing change.
    await press('See the new plan');
    expect(fixture.nativeElement.textContent).toContain('Change a plate or add a model');
    http.expectNone((request) => request.method === 'POST');
  });

  it('moves, skips and changes copies inline in one tap each', async () => {
    const queue = '/api/v1/planner/queue';
    const item = {
      item_id: 'p1',
      project_id: 'p1',
      run_ids: ['r1'],
      missing_part_ids: [],
      reasons: [],
      state: 'queued',
      version: 1,
    };
    await answer(http, queue, [item]);
    for (const [label, operation] of [
      ['Next', 'next'],
      ['+1 set', 'increment'],
      ['−1 set', 'decrement'],
      ['Skip for now', 'skip'],
      ['Resume', 'resume'],
    ]) {
      await press(label);
      const change = http.expectOne(queue + '/p1');
      expect(change.request.method).toBe('PATCH');
      expect(change.request.body).toEqual({ version: item.version, operation });
      item.version++;
      item.state = operation === 'skip' ? 'skipped' : 'queued';
      change.flush({ ...item });
      await settle();
      http.match(queue).forEach((request) => request.flush([{ ...item }]));
      http.match(EDIT).forEach((request) => request.flush(VIEW));
      await settle();
    }
  });

  it('shows missing deadline fields at the fields and at Set deadline', async () => {
    await press('Last print done by: no deadline');
    await press('Set deadline');
    const picker = document.querySelector('app-deadline-picker')!;
    const fields = [...picker.querySelectorAll('.err-t')].map((e) => e.textContent?.trim());
    const reasons = [...picker.querySelectorAll('app-submit-summary button')].map((e) =>
      e.textContent?.trim(),
    );
    expect(fields).toEqual(['Enter a day.', 'Enter a time.']);
    expect(reasons).toEqual(fields);
    http.expectNone(DRAFT);
  });

  it('adds one copy of this plate in one tap and keeps the lower bound visible', async () => {
    await press('− copy');
    expect(fixture.nativeElement.textContent).toContain('Keep at least one copy.');
    http.expectNone(DRAFT);
    await press('+ copy');
    expect(http.expectOne(DRAFT).request.body.changes).toEqual([
      { kind: 'copies', project_id: 'p1', plate_id: 'a', copies: 2 },
    ]);
  });

  it('stores a choice in the draft at once', async () => {
    button('Optional').click();
    await settle();

    const change = http.expectOne(DRAFT);

    expect(change.request.method).toBe('PATCH');
    expect(change.request.body).toEqual({
      changes: [{ kind: 'needed', project_id: 'p1', plate_id: 'a', is_optional: true }],
    });
  });

  it('shows the stored choice again when the server refuses the new one', async () => {
    button('Optional').click();
    await settle();
    await answer(http, DRAFT, REFUSED, 409);

    expect(button('Needed').getAttribute('aria-pressed')).toBe('true');
    expect(button('Optional').getAttribute('aria-pressed')).toBe('false');
  });
});

describe('EditPage deadlines', () => {
  afterEach(cleanUpPage);

  it.each([false, true])(
    'uses the planner day across midnight (sample project: %s)',
    async (isDemo) => {
      const deviceTime = Date.parse('2026-12-28T12:00:00Z');
      const now = signal(deviceTime);
      const http = await setUpOrganise([{ provide: Clock, useValue: { now } }]);
      const fixture = TestBed.createComponent(EditPage);
      document.querySelector('main')!.append(fixture.nativeElement);

      await settle();
      http.expectOne(PLAN).flush({ now: '2026-01-15T22:59:59Z' });
      await answer(http, EDIT, {
        ...VIEW,
        projects: [
          {
            ...VIEW.projects[0],
            is_demo: isDemo,
            deadline_at: '2026-01-16T18:45:00Z',
          },
        ],
      });
      expect(button('Last print done by: tomorrow, 19:45')).toBeTruthy();

      now.set(deviceTime + 1_000);
      await settle();

      expect(button('Last print done by: today, 19:45')).toBeTruthy();
      http.expectNone(PLAN);
    },
  );
});

it('uses the same confirmation wording when editing a plate that needs a result', () => {
  expect(startedText('to_confirm')).toBe('Confirm print');
});

const REFUSED = { code: 'refused', detail: 'Not now.', status: 409, about_key: true };

const part = (id: string, name: string) => ({
  id,
  name,
  kind: 'required',
  quantity: 1,
  best_revision_id: `${id}-1`,
  revisions: [{ id: `${id}-1` }],
});

describe('EditPage, "Parts and colours"', () => {
  let http: HttpTestingController;

  const PROJECT = {
    ...VIEW.projects[0],
    has_several_parts: true,
    deadline_at: '2026-02-01T17:00:00Z',
    when_late: 'plan_anyway',
    parts: [] as { part_id: string; is_included: boolean }[],
  };

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise();

    const fixture = TestBed.createComponent(EditPage);

    document.querySelector('main')!.append(fixture.nativeElement);
    await answer(http, EDIT, { ...VIEW, projects: [PROJECT] });
  });

  afterEach(cleanUpPage);

  async function open(project: object = {}): Promise<void> {
    await press('Parts and colours');
    await answer(http, EDIT, { ...VIEW, projects: [{ ...PROJECT, ...project }] });
    await answer(http, '/api/v1/library/models/guard', {
      name: 'Fan guard',
      parts: [part('ring', 'Ring'), part('grid', 'Grid')],
    });
  }

  const choose = async (text: string, index: number) => {
    [...document.querySelectorAll<HTMLButtonElement>('button')]
      .filter((one) => one.textContent?.trim() === text)
      [index].click();
    await settle();
  };

  it('asks about parts without a stored choice, and saves only what the owner chose', async () => {
    await open();

    await press('Use these choices');

    http.expectNone(DRAFT);
    expect(document.body.textContent).toContain('Choose for every part.');

    await choose('Print it', 0);
    await choose('Leave it out', 1);
    await press('Use these choices');

    expect(http.expectOne(DRAFT).request.body.changes[0].parts).toEqual([
      { part_id: 'ring', is_included: true },
      { part_id: 'grid', is_included: false },
    ]);
  });

  it('opens with the choice that the project has', async () => {
    const parts = [
      { part_id: 'ring', is_included: false },
      { part_id: 'grid', is_included: true },
    ];

    await open({ sets: 3, parts });
    await press('Use these choices');

    expect(http.expectOne(DRAFT).request.body.changes[0]).toEqual({
      kind: 'parts',
      project_id: 'p1',
      sets: 3,
      parts,
    });
  });

  it('says that the parts didn’t load, and tries again', async () => {
    await press('Parts and colours');
    await answer(http, EDIT, REFUSED, 500);

    expect(document.body.textContent).toContain('The parts didn’t load');

    await press('Try again');
    await answer(http, EDIT, { ...VIEW, projects: [PROJECT] });
    await answer(http, '/api/v1/library/models/guard', { name: 'Fan guard', parts: [] });

    expect(document.body.textContent).toContain('What to build: Fan guard');
  });

  it('shows the stored "If that can\u2019t be met" again after a refusal', async () => {
    await press('Tell me, don\u2019t plan');
    await answer(http, DRAFT, REFUSED, 409);

    expect(button('Plan it anyway').getAttribute('aria-pressed')).toBe('true');
  });
});
