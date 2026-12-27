import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';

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

  beforeEach(() => {
    vi.useFakeTimers();

    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });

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
