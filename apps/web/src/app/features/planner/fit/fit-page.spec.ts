import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { FORM_SURFACES } from '../../../shared/ui/forms';
import { Surfaces } from '../../../shared/ui/surface';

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
        provideRouter([]),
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

  const button = (words: string) =>
    [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')].find(
      (one) => one.textContent!.trim() === words,
    )!;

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

  it('asks what is wrong before it saves a part that doesn’t fit', async () => {
    button('Doesn’t fit').click();
    await settle();
    http.expectOne('/api/v1/planner/previews');
    button('Save the answer only').click();
    await settle();

    http.expectNone('/api/v1/planner/fit');
    expect((fixture.nativeElement as HTMLElement).textContent).toContain('Choose what’s wrong.');
  });
});
