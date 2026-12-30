import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';

import { makeQuickFixtures } from '../../../core/api/quick-fixtures';
import { QUICK_RESULT_PORT } from '../../../shared/prints/result-form/quick-result-port';
import { mockQuickResultPort } from '../../../shared/prints/result-form/quick-result-testing';
import type { PlanItem } from '../data/planner-store';
import { LIST_REFRESH_MS } from '../data/planner-store';
import { PlannerPage } from './planner-page';

const item = (name: string, waiting = 2): PlanItem => ({
  project_id: name,
  version: 1,
  model_id: `model-${name}`,
  model_name: name,
  sets: 1,
  added_at: '2026-01-15T17:00:00Z',
  state: 'open',
  closed_at: null,
  prints_total: 2,
  prints_waiting: waiting,
  plates: [],
  progress: { is_printing: false, has_print_to_confirm: false, holds_filament: false },
});

const pageOf = (state: string) => ({
  state,
  now: '2026-01-15T17:16:00Z',
  calculation_id: null,
  open_proposal_id: null,
  left_out: 0,
  totals: null,
});

describe('PlannerPage', () => {
  let fixture: ComponentFixture<PlannerPage>;
  let http: HttpTestingController;
  let pageAnswered: boolean;
  let port: ReturnType<typeof mockQuickResultPort>;

  beforeEach(() => {
    vi.useFakeTimers();

    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });

    port = mockQuickResultPort({ kind: 'cancelled' });
    TestBed.overrideProvider(QUICK_RESULT_PORT, { useValue: port });
    http = TestBed.inject(HttpTestingController);
    pageAnswered = false;
    fixture = TestBed.createComponent(PlannerPage);
    fixture.detectChanges();
  });

  afterEach(() => {
    fixture.destroy();
    vi.useRealTimers();
  });

  const text = () => (fixture.nativeElement as HTMLElement).textContent ?? '';

  const links = () =>
    [...(fixture.nativeElement as HTMLElement).querySelectorAll('a')].map((link) =>
      link.getAttribute('href'),
    );

  async function answerPage(state: string): Promise<void> {
    http.expectOne('/api/v1/planner/page').flush(pageOf(state));
    await vi.advanceTimersByTimeAsync(0);
    fixture.detectChanges();
  }

  async function answer(items: PlanItem[], total = items.length): Promise<void> {
    if (!pageAnswered) {
      pageAnswered = true;
      await answerPage(total === 0 ? 'first_use' : 'nothing_planned');
    }

    http
      .expectOne((request) => request.url === '/api/v1/planner/items')
      .flush({ items, total, limit: 24, offset: 0 });
    await vi.advanceTimersByTimeAsync(500);
    fixture.detectChanges();
  }

  async function fail(url = '/api/v1/planner/items'): Promise<void> {
    http
      .expectOne((request) => request.url === url)
      .flush(null, { status: 500, statusText: 'Server Error' });
    await vi.advanceTimersByTimeAsync(500);
    fixture.detectChanges();
  }

  it.each([
    ['Started', 'started'],
    ['Done', 'good'],
    ['Failed', 'failed'],
  ])('passes %s to the result controller in one tap without a schedule', async (label, action) => {
    const { forecast } = makeQuickFixtures();
    const run = forecast.next_run_id!;

    await answer([
      {
        ...item('Box'),
        plates: [
          {
            plate_id: 'p',
            name: 'Clip',
            number: '01',
            prints: [{ run_id: run, copy_number: 1, is_demo: false, is_waiting: true, spools: [] }],
          },
        ],
      },
    ]);
    http.expectOne('/api/v1/planner/queue/forecast').flush(forecast);
    await vi.advanceTimersByTimeAsync(0);
    fixture.detectChanges();

    expect(text()).toContain('Clip');
    expect(text()).toContain('≈24 g');
    expect(text()).toContain('29 g held');
    expect(text()).toContain('Needs slicing');

    const buttons = [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')];
    buttons.find((one) => one.textContent?.trim() === label)!.click();
    await vi.advanceTimersByTimeAsync(0);

    expect(port.calls).toEqual([
      {
        input: {
          use: 'log',
          displayed: { spools: [], grams: forecast.rows[0].estimate_g, pieces: null },
          about: { plannedRunId: run, plateId: 'p', name: 'Clip' },
        },
        action,
      },
    ]);
    http.expectNone('/api/v1/planner/calculations');
  });

  it.each([
    ['Done', 'good', 'running'],
    ['Failed', 'failed', 'running'],
    ['Done', 'good', 'waiting'],
  ])(
    'passes %s to the existing print (%s, %s) before the next ready plate',
    async (label, action, state) => {
      const { forecast } = makeQuickFixtures();
      await answer([item('Box')]);
      http.expectOne('/api/v1/planner/queue/forecast').flush({
        ...forecast,
        rows: [
          forecast.rows[0],
          {
            ...forecast.rows[0],
            run_id: 'earlier-run',
            state,
            reasons: state === 'waiting' ? ['Result still open.'] : [],
            attempt_id: 'started-print',
          },
        ],
      });
      await vi.advanceTimersByTimeAsync(0);
      fixture.detectChanges();

      const buttons = [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')];
      expect(buttons.some((one) => one.textContent?.trim() === 'Started')).toBe(false);
      buttons.find((one) => one.textContent?.trim() === label)!.click();
      await vi.advanceTimersByTimeAsync(0);
      expect(port.calls).toEqual([
        {
          input: {
            use: 'confirm',
            printId: 'started-print',
            displayed: { spools: [], pieces: null, grams: undefined },
          },
          action,
        },
      ]);
    },
  );

  it('distinguishes changing the print from changing the queue on the same card', async () => {
    const { forecast, queue } = makeQuickFixtures();
    await answer([item('Clip')]);
    http.expectOne('/api/v1/planner/queue/forecast').flush({
      ...forecast,
      items: [queue],
      rows: [{ ...forecast.rows[0], plate_id: 'p', plate_name: 'Front hood' }],
    });
    await vi.advanceTimersByTimeAsync(0);
    fixture.detectChanges();
    const actions = [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')].map(
      (one) => one.textContent?.trim(),
    );
    expect(actions).toContain('Change print');
    expect(actions).toContain('Change queue');
    expect(actions).not.toContain('Change');
  });

  it('asks to refresh a running row with no print ID instead of logging it again', async () => {
    const { forecast } = makeQuickFixtures();
    await answer([item('Box')]);
    http.expectOne('/api/v1/planner/queue/forecast').flush({
      ...forecast,
      rows: [{ ...forecast.rows[0], state: 'running', attempt_id: null }],
    });
    await vi.advanceTimersByTimeAsync(0);
    fixture.detectChanges();
    expect(text()).toContain('Couldn’t find this print');
    const buttons = [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')];
    expect(buttons.some((one) => one.textContent?.trim() === 'Done')).toBe(false);
    buttons.find((one) => one.textContent?.trim() === 'Refresh queue')!.click();
    await vi.advanceTimersByTimeAsync(0);
    http.expectOne('/api/v1/planner/queue/forecast').flush(forecast);
    expect(port.calls).toEqual([]);
  });

  it.each([
    ['Fits', 'fits'],
    ['Doesn’t fit', 'does_not_fit'],
  ])('saves %s inline in one tap without a reason or a schedule', async (label, answerFit) => {
    const { forecast } = makeQuickFixtures();
    forecast.rows[1].reasons = ['Waiting for a fit check.'];
    await answer([item('Box')]);
    http.expectOne('/api/v1/planner/queue/forecast').flush(forecast);
    await vi.advanceTimersByTimeAsync(0);
    fixture.detectChanges();
    http.expectOne('/api/v1/planner/fit').flush({
      plates: [
        {
          plate: { run_id: 'test', plate_id: 'p', name: 'Clip' },
          parts: [{ part_id: 'part', name: 'Pin', answer: null }],
          can_answer: true,
          note: null,
          photo_id: null,
        },
      ],
    });
    await vi.advanceTimersByTimeAsync(0);
    fixture.detectChanges();

    const buttons = [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')];
    buttons.find((one) => one.textContent?.trim() === label)!.click();
    await vi.advanceTimersByTimeAsync(0);
    const save = http.expectOne('/api/v1/planner/fit');
    expect(save.request.body.plates).toEqual([
      {
        run_id: 'test',
        parts: [{ part_id: 'part', answer: answerFit }],
        note: null,
        photo_id: null,
      },
    ]);
    http.expectNone('/api/v1/planner/previews');
  });

  it('sends the displayed choice and channel in one Started tap before the draft loads', async () => {
    const { forecast } = makeQuickFixtures();
    const run = forecast.next_run_id!;
    await answer([item('Box')]);
    http.expectOne('/api/v1/planner/queue/forecast').flush(forecast);
    await vi.advanceTimersByTimeAsync(0);
    fixture.detectChanges();
    http.expectOne('/api/v1/planner/plates/' + run + '/spools').flush({
      groups: [
        {
          channel: 3,
          choices: [
            { is_planned: true, spool: { spool_id: 'b', label: 'Black B' } },
            { is_chosen: true, spool: { spool_id: 'a', label: 'Black A' } },
          ],
        },
      ],
      plates: [{ run_id: run, plate_id: 'p', name: 'Clip', number: '01' }],
    });
    await vi.advanceTimersByTimeAsync(0);
    fixture.detectChanges();
    expect(text()).toContain('Black A');
    const buttons = [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')];
    buttons.find((one) => one.textContent?.trim() === 'Started')!.click();
    await vi.advanceTimersByTimeAsync(0);
    expect(port.calls).toHaveLength(1);
    expect(port.calls[0]).toMatchObject({
      action: 'started',
      input: { displayed: { ids: ['a'], channels: [3], spools: ['Black A'] } },
    });
  });

  it('keeps a second unassigned colour in one Started tap before the draft loads', async () => {
    const { forecast } = makeQuickFixtures();
    const run = forecast.next_run_id!;
    await answer([item('Box')]);
    http.expectOne('/api/v1/planner/queue/forecast').flush(forecast);
    await vi.advanceTimersByTimeAsync(0);
    fixture.detectChanges();
    http.expectOne('/api/v1/planner/plates/' + run + '/spools').flush({
      groups: [
        {
          channel: 3,
          choices: [
            { is_planned: true, spool: { spool_id: 'b', label: 'Black B' } },
            { is_chosen: true, spool: { spool_id: 'a', label: 'Black A' } },
          ],
        },
        { channel: 4, choices: [] },
      ],
      plates: [{ run_id: run, plate_id: 'p', name: 'Clip', number: '01' }],
    });
    await vi.advanceTimersByTimeAsync(0);
    fixture.detectChanges();
    expect(text()).toContain('Black A');
    const buttons = [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')];
    buttons.find((one) => one.textContent?.trim() === 'Started')!.click();
    await vi.advanceTimersByTimeAsync(0);
    expect(port.calls).toHaveLength(1);
    expect(port.calls[0]).toMatchObject({
      action: 'started',
      input: { displayed: { ids: ['a', ''], channels: [3, 4], spools: ['Black A', ''] } },
    });
  });

  it('keeps an all-waiting queue actionable without inventing time, grams or a start', async () => {
    const { forecast } = makeQuickFixtures();
    const [row] = forecast.rows;
    await answer([item('Box')]);
    http.expectOne('/api/v1/planner/queue/forecast').flush({
      ...forecast,
      next_run_id: null,
      ready: 0,
      waiting: 1,
      rows: [
        {
          ...row,
          state: 'waiting',
          reasons: ['Needs a new slice.'],
          duration_s: null,
          estimate_g: null,
          reserved_g: null,
        },
      ],
    });
    await vi.advanceTimersByTimeAsync(0);
    fixture.detectChanges();
    http.expectOne('/api/v1/planner/plates/' + row.run_id + '/spools').flush({
      groups: [],
      plates: [{ run_id: row.run_id, plate_id: 'p', name: 'Clip', number: '01' }],
    });
    await vi.advanceTimersByTimeAsync(0);
    fixture.detectChanges();

    expect(text()).toContain('Needs a new slice.');
    expect(text()).toContain('Grams unknown');
    expect(text()).toContain('Time unknown');
    expect(text()).not.toContain('0 g held');
    const buttons = [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')];
    buttons.find((one) => one.textContent?.trim() === 'Started')!.click();
    await vi.advanceTimersByTimeAsync(0);
    expect(port.calls).toHaveLength(1);
    expect(port.calls[0].action).toBe('started');
    http.expectNone('/api/v1/planner/calculations');
  });

  it('stays on the page when a calculation it didn’t start finishes', async () => {
    const navigate = vi.spyOn(TestBed.inject(Router), 'navigateByUrl');

    http
      .expectOne('/api/v1/planner/page')
      .flush({ ...pageOf('nothing_planned'), calculation_id: 'c1' });
    await vi.advanceTimersByTimeAsync(0);
    fixture.detectChanges();
    http.expectOne('/api/v1/planner/calculations/c1').flush({
      calculation_id: 'c1',
      state: 'done',
      outcome: 'new_plan',
      proposal_id: 'p1',
    });
    await vi.advanceTimersByTimeAsync(0);
    fixture.detectChanges();

    expect(navigate).not.toHaveBeenCalled();
    http.expectOne('/api/v1/planner/page');
  });

  it('explains the planner when nothing is on the list', async () => {
    await answer([]);

    expect(text()).toContain('Nothing planned yet');
    expect(links()).toEqual(['/planner/add', '/settings/planning', '/projects']);
  });

  it('lists the projects that wait, and says nothing is reserved', async () => {
    await answer([item('NAS enclosure'), item('Split sleeve', 1)]);

    expect(text()).toContain('2 projects wait for a plan');
    expect(text()).toContain('NAS enclosure and Split sleeve. Nothing is reserved.');
    expect(text()).toContain('2 prints, 1 not started');
    expect(links()).toEqual([
      '/planner/add',
      '/planner/edit',
      '/models/model-NAS%20enclosure',
      '/models/model-Split%20sleeve',
      '/projects',
    ]);
  });

  it('doesn’t say that nothing is reserved while a project holds filament', async () => {
    const holding = {
      ...item('NAS enclosure'),
      progress: { is_printing: true, has_print_to_confirm: false, holds_filament: true },
    };

    await answer([holding, item('Split sleeve')]);

    expect(text()).toContain('NAS enclosure and Split sleeve.');
    expect(text()).not.toContain('Nothing is reserved');
    expect(text()).toContain('Printing now');
  });

  it('doesn’t say that nothing is reserved while not every project is loaded', async () => {
    await answer([item('NAS enclosure')], 25);

    expect(text()).not.toContain('Nothing is reserved');
  });

  it('says that the plan didn’t load', async () => {
    await fail('/api/v1/planner/page');

    expect(text()).toContain('The plan didn’t load');
  });

  it('keeps the list when a refresh fails', async () => {
    await answer([item('NAS enclosure')]);
    await vi.advanceTimersByTimeAsync(LIST_REFRESH_MS);
    await answerPage('nothing_planned');
    await fail();

    expect(text()).toContain('NAS enclosure');
    expect(text()).toContain('Couldn’t refresh.');
  });

  it('shows more projects on request', async () => {
    const items = Array.from({ length: 25 }, (_, index) => item(`project-${index + 1}`));

    await answer(items.slice(0, 24), 25);

    const more = [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')].find(
      (button) => button.textContent?.includes('Show 1 more'),
    )!;

    more.click();
    await vi.advanceTimersByTimeAsync(0);
    await answer(items, 25);

    expect(text()).toContain('project-25');
  });
});
