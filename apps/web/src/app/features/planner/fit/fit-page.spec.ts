import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { FORM_SURFACES } from '../../../shared/ui/forms';
import { Surfaces } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';

import type { components } from '../../../core/api/generated/api';
import { FitPage } from './fit-page';

type FitView = components['schemas']['FitView'];

const plate = (runId: string): FitView['plates'][number] => ({
  plate: {
    run_id: runId,
    plate_id: `plate-${runId}`,
    project_id: 'project',
    project_name: 'Enclosure',
    number: runId,
    name: 'Tests',
    part_names: ['Clip test'],
    copy_number: 1,
    has_copies: false,
    try_number: 1,
    is_demo: false,
  },
  times: {
    starts_at: null,
    ends_at: null,
    off_bed_at: null,
    start_is_tentative: false,
    end_is_tentative: false,
  },
  can_answer: true,
  is_confirmed: true,
  parts: [
    {
      part_id: `part-${runId}`,
      revision_id: 'revision',
      name: 'Clip test',
      good_pieces: 1,
      answer: null,
    },
  ],
  reason: null,
  note: null,
  photo_id: null,
  new_version_at: null,
});

const VIEW: FitView = {
  project_id: 'project',
  project_name: 'Enclosure',
  plates: [plate('01')],
  waiting: [plate('03').plate],
  next_plate: null,
  next_start_at: null,
  new_version_default_at: null,
};

describe('FitPage', () => {
  let fixture: ComponentFixture<FitPage>;
  let http: HttpTestingController;

  beforeEach(async () => {
    vi.useFakeTimers();

    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([{ path: 'planner', children: [] }]),
        { provide: FORM_SURFACES, useExisting: Surfaces },
      ],
    });

    http = TestBed.inject(HttpTestingController);
    fixture = TestBed.createComponent(FitPage);
    fixture.detectChanges();
    http.expectOne((request) => request.url === '/api/v1/planner/fit').flush(VIEW);
    await settle();
  });

  afterEach(() => {
    fixture.destroy();
    vi.useRealTimers();
  });

  async function settle(): Promise<void> {
    await vi.advanceTimersByTimeAsync(600);
    fixture.detectChanges();
  }

  /** Loads another check in place of the one of one test. */
  async function show(view: FitView): Promise<void> {
    fixture.destroy();
    fixture = TestBed.createComponent(FitPage);
    fixture.detectChanges();
    http.expectOne((request) => request.url === '/api/v1/planner/fit').flush(view);
    await settle();
  }

  async function press(words: string, nth = 0): Promise<void> {
    [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')]
      .filter((one) => one.textContent!.trim() === words)
      [nth].click();
    await settle();
  }

  const button = (words: string) =>
    [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')].find(
      (one) => one.textContent!.trim() === words,
    )!;

  it('explains an empty answer at the field and the button without a write', async () => {
    await press('Save answers');
    const page = fixture.nativeElement as HTMLElement;
    const message = 'Choose a fit answer for at least one part.';
    expect(page.querySelector('.err-t')?.textContent).toContain(message);
    expect(page.querySelector('app-submit-summary')?.textContent).toContain(message);
    expect(document.activeElement).toBe(button('Fits'));
    http.expectNone('/api/v1/planner/fit');
  });

  it('sends the answer without accepting a plan', async () => {
    button('Fits').click();
    await settle();
    button('Save, it fits').click();
    await settle();

    const request = http.expectOne('/api/v1/planner/fit');

    expect(request.request.body.plates).toEqual([
      expect.objectContaining({
        run_id: '01',
        parts: [{ part_id: 'part-01', answer: 'fits' }],
        reason: null,
        new_version_at: null,
      }),
    ]);
  });

  it('quick rule 2 lets a failed fit stand alone, without a reason', async () => {
    button('Doesn’t fit').click();
    await settle();
    http.expectOne('/api/v1/planner/previews');
    expect(button('Accept new plan')).toBeUndefined();
    button('Save the answer only').click();
    await settle();

    const request = http.expectOne('/api/v1/planner/fit');

    expect(request.request.body.plates[0]).toMatchObject({
      parts: [{ part_id: 'part-01', answer: 'does_not_fit' }],
      reason: null,
      new_version_at: null,
    });
  });

  it('preserves separate revised-slice dates for two failed tests', async () => {
    const dates = ['2027-01-03T11:25:00.000Z', '2027-01-06T09:10:00.000Z'];
    await show({
      ...VIEW,
      plates: dates.map((date, i) => ({ ...plate('0' + (i + 1)), new_version_at: date })),
    });
    await press('Doesn’t fit', 0);
    await press('Doesn’t fit', 1);
    await press('Save the answer only');
    const sent = http.expectOne('/api/v1/planner/fit').request.body.plates;
    expect(sent.map((row: { new_version_at: string }) => Date.parse(row.new_version_at))).toEqual(
      dates.map((date) => Date.parse(date)),
    );
  });

  it('shows no new plan when two tests don’t fit', async () => {
    await show({ ...VIEW, plates: [plate('01'), plate('02')] });
    await press('Doesn’t fit', 0);
    await press('Doesn’t fit', 1);

    // The first misfit alone was asked about, before the second was answered: never both.
    http.match('/api/v1/planner/previews');
    expect(button('Accept new plan')).toBeUndefined();
    expect(button('Save the answer only')).toBeDefined();
  });

  it('waits for the test that isn’t printed yet', async () => {
    await show({ ...VIEW, plates: [plate('01'), { ...plate('02'), can_answer: false }] });
    await press('Doesn’t fit');

    http.expectNone('/api/v1/planner/previews');
    expect(button('Accept new plan')).toBeUndefined();
    expect(button('Save, it fits')).toBeUndefined();
    expect(button('Save answers')).toBeDefined();
  });

  it('names no next plate while the check is still open', async () => {
    const success = vi.spyOn(TestBed.inject(Toasts), 'success');

    await show({ ...VIEW, next_plate: plate('03').plate });
    await press('Fits');
    await press('Save, it fits');
    http
      .expectOne('/api/v1/planner/fit')
      .flush({ event_id: 'event', all_fit: false, is_open: true, needs_new_plan: false });
    await settle();

    expect(success.mock.calls[0][0]).toBe('Fit saved');
  });

  it('asks to calculate again after the plan changed under it', async () => {
    await press('Doesn’t fit');
    (fixture.nativeElement as HTMLElement).querySelector('summary')!.click();
    await press('Too tight');
    http.expectOne('/api/v1/planner/previews').flush({
      took_too_long: false,
      offer: 'old offer',
      headline: null,
      moves: [],
      rows: [],
    });
    await settle();
    await press('Accept new plan');
    http
      .expectOne('/api/v1/planner/plan/accept-change')
      .flush(
        { code: 'plan_changed', detail: 'Something changed since.' },
        { status: 409, statusText: 'Conflict' },
      );
    await settle();
    http.expectOne((request) => request.url === '/api/v1/planner/fit').flush(VIEW);
    await settle();

    expect(button('Accept new plan')).toBeUndefined();

    await press('Calculate again');
    http.expectOne('/api/v1/planner/previews');
  });
});
