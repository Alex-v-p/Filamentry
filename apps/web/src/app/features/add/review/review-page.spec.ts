import { HttpTestingController } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';

import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import {
  answer,
  button,
  press,
  setUpOrganise,
  toastText,
  type,
} from '../../library/select/organise-testing';
import type { ImportDetail } from '../data/import-types';
import { ReviewPage } from './review-page';

const FILE = '/api/v1/imports/files/one';

function detail(changes: Partial<ImportDetail> = {}): ImportDetail {
  return {
    id: 'one',
    version: 1,
    status: 'ready',
    question: null,
    file_name: 'knob.stl',
    goes_with: [],
    size_bytes: 88_000,
    found: null,
    model_id: null,
    device: 'computer',
    folder_id: null,
    is_demo: false,
    reason_code: null,
    limit: null,
    measured: null,
    created_at: '2026-01-15T10:00:00Z',
    finished_at: null,
    draft: { tags: [] } as unknown as ImportDetail['draft'],
    filled_in: {
      name: 'Knob',
      collection: 'Incoming',
      creator: null,
      licence: null,
      source_url: null,
      description: null,
      suggested_tags: ['32 mm'],
    },
    stored_file_id: 'stored',
    review: {
      questions: [],
      parts: [],
      plates: [],
      revisions: [],
      can_save: true,
      waiting_for: [],
      outcome_key: 'outcome-1',
      ticks_cleared: false,
      problem_code: null,
    },
    next_question: null,
    ...changes,
  };
}

describe('ReviewPage', () => {
  let http: HttpTestingController;
  let fixture: ComponentFixture<ReviewPage>;

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise();
    vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);
    fixture = TestBed.createComponent(ReviewPage);
    fixture.componentRef.setInput('importId', 'one');
    document.querySelector('main')!.append(fixture.nativeElement);
  });

  afterEach(cleanUpPage);

  it('adds the file, goes to the model and can take it back for a while', async () => {
    await answer(http, FILE, detail());
    await press('Add to library');

    const request = http.expectOne(`${FILE}/add`);

    expect(request.request.body).toEqual({ version: 1, outcome_key: 'outcome-1' });
    request.flush({ model_id: 'model', revision_ids: [], undo_until: '2026-01-15T10:00:10Z' });
    await settle();

    expect(TestBed.inject(Router).navigateByUrl).toHaveBeenCalledWith('/models/model');
    expect(toastText()).toContain('Knob was added to your library');

    await press('Undo');
    await answer(http, `${FILE}/take-back`, detail());

    expect(TestBed.inject(Router).navigateByUrl).toHaveBeenCalledWith('/add/one');
  });

  it('saves a typed name in the draft', async () => {
    await answer(http, FILE, detail());
    await type('input[maxlength="500"]', 'Drawer knob');
    await vi.waitFor(() => http.expectOne(`${FILE}/draft`), { timeout: 2000 });
  });

  it('shows the new outcome and adds nothing when it changed meanwhile', async () => {
    await answer(http, FILE, detail());
    await press('Add to library');
    await answer(
      http,
      `${FILE}/add`,
      { code: 'outcome_changed', detail: 'This changed.', status: 409, about_key: true },
      409,
    );
    await answer(http, FILE, detail({ version: 2 }));

    expect(fixture.nativeElement.textContent).toContain('Nothing was added');
    expect(TestBed.inject(Router).navigateByUrl).not.toHaveBeenCalled();
  });

  it('asks where the file belongs and sends the choice with "Use this one from now on"', async () => {
    await answer(
      http,
      FILE,
      detail({
        review: {
          ...detail().review!,
          can_save: false,
          waiting_for: ['answer'],
          questions: [
            {
              code: 'close_shape',
              is_required: true,
              suggested: null,
              shapes: [],
              files: [],
              plates: [],
              here_file_id: null,
              choices: [
                {
                  kind: 'new_revision',
                  model_id: 'model',
                  model_name: 'Old knob',
                  is_archived: false,
                  is_demo: false,
                  part_id: 'part',
                  part_name: null,
                  revision_id: 'revision',
                  revision_label: '1',
                  plate_id: null,
                  plate_number: null,
                  plate_name: null,
                  match: 'close',
                  reasons: ['same_name'],
                },
              ],
            },
          ],
        },
      }),
    );

    expect(button('Add to library').getAttribute('aria-disabled')).toBe('true');

    (fixture.nativeElement.querySelector('input[type="radio"]') as HTMLInputElement).click();
    await settle();

    const request = http.expectOne(`${FILE}/draft`);

    expect(request.request.body.changes.belongs_to.kind).toBe('new_revision');
    expect(request.request.body.changes.revision).toEqual({ use_now: true });
    request.flush(detail({ version: 2 }));
  });
});
