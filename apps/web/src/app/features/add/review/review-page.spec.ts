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

  it('asks where the file belongs and sends the choice without answering "Use this one from now on"', async () => {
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
    expect(request.request.body.changes.revision).toBeNull();
    request.flush(detail({ version: 2 }));
  });

  const revision = {
    part_name: 'Sleeve',
    label: 'c',
    is_new_part: false,
    is_in_use: false,
    in_use_label: 'b',
  };

  const place = { kind: 'new_revision' as const, model_id: 'model', contents: [] };

  const model = {
    id: 'model',
    name: 'Fan guard',
    is_demo: false,
    parts: [
      { id: 'front', name: 'Front sleeve' },
      { id: 'rear', name: 'Rear sleeve' },
    ],
  };

  const MODEL = '/api/v1/library/models/model';

  const shape = (key: string, name: string, guess: string | null) => ({
    name,
    quantity: 1,
    kind: 'needed' as const,
    object_keys: [key],
    object_names: [name],
    existing_part_id: guess,
    change: 'new' as const,
    confidence: 'unsure' as const,
    reasons: [],
    revision_label: null,
    is_same_shape: false,
    answer: null,
  });

  const whichPart = {
    code: 'which_part' as const,
    is_required: true,
    suggested: null,
    choices: [],
    files: [],
    plates: [],
    here_file_id: null,
    shapes: [shape('1', 'body_1', 'rear'), shape('2', 'body_2', null)],
  };

  const stored = (changes: Record<string, unknown>) =>
    ({ tags: [], ...changes }) as unknown as ImportDetail['draft'];

  const text = () => fixture.nativeElement.textContent as string;

  it('leaves the box unticked while another revision stays in use', async () => {
    await answer(
      http,
      FILE,
      detail({
        draft: stored({ belongs_to: place }),
        review: { ...detail().review!, revisions: [revision] },
      }),
    );

    const box = fixture.nativeElement.querySelector('input[type="checkbox"]') as HTMLInputElement;

    expect(box.checked).toBe(false);
  });

  it('names the chosen model after a reload', async () => {
    await answer(http, FILE, detail({ draft: stored({ belongs_to: place }) }));
    await answer(http, MODEL, model);

    expect(button('Add to Fan guard')).toBeTruthy();
    expect(text()).toContain('It will be added to Fan guard.');
  });

  it('offers every part of the model, and keeps the question when it is refused', async () => {
    const twice = ['1', '2'].map((key) => ({
      object_keys: [key],
      role: 'part',
      part_id: 'rear',
    }));

    await answer(
      http,
      FILE,
      detail({
        draft: stored({ belongs_to: place }),
        review: { ...detail().review!, can_save: false, questions: [whichPart] },
      }),
    );
    await answer(http, MODEL, model);

    const options = () =>
      [...fixture.nativeElement.querySelectorAll('select option')].map((one) =>
        (one as HTMLOptionElement).textContent!.trim(),
      );

    expect(options()).toContain('Front sleeve');
    expect(options()).toContain('Rear sleeve');
    expect(options()).not.toContain('body_1');

    const select = fixture.nativeElement.querySelectorAll('select')[1] as HTMLSelectElement;

    select.value = 'rear';
    select.dispatchEvent(new Event('change'));
    await settle();
    await answer(
      http,
      `${FILE}/draft`,
      detail({
        version: 2,
        draft: stored({ belongs_to: place, shapes: twice }),
        review: {
          ...detail().review!,
          can_save: false,
          waiting_for: ['answer'],
          problem_code: 'part_chosen_twice',
        },
      }),
    );

    expect(text()).toContain('Rear sleeve is chosen twice.');
    expect(fixture.nativeElement.querySelectorAll('select')).toHaveLength(2);
  });

  it('keeps the other questions when a refused review still asks for the place', async () => {
    const whichPlace = {
      ...whichPart,
      code: 'close_shape' as const,
      suggested: place,
      shapes: [],
    };
    const twice = ['1', '2'].map((key) => ({
      object_keys: [key],
      role: 'part',
      part_id: 'rear',
    }));
    const asking = { ...detail().review!, can_save: false, waiting_for: ['answer' as const] };

    await answer(http, FILE, detail({ review: { ...asking, questions: [whichPlace, whichPart] } }));
    await answer(http, MODEL, model);

    const selects = () =>
      fixture.nativeElement.querySelectorAll(
        'app-part-per-shape select',
      ) as NodeListOf<HTMLSelectElement>;

    selects()[1].value = 'rear';
    selects()[1].dispatchEvent(new Event('change'));
    await settle();
    await answer(
      http,
      `${FILE}/draft`,
      detail({
        version: 2,
        draft: stored({ shapes: twice }),
        review: { ...asking, questions: [whichPlace], problem_code: 'part_chosen_twice' },
      }),
    );

    expect(selects()).toHaveLength(2);
    expect(text()).toContain('Rear sleeve is chosen twice.');
  });

  it('keeps typed part names when the file is loaded again', async () => {
    const parts = ['1', '2'].map((key) => ({
      name: `Object ${key}`,
      quantity: 1,
      kind: 'needed' as const,
      object_keys: [key],
      object_names: [key],
      existing_part_id: null,
      change: 'new' as const,
      confidence: 'unsure' as const,
      reasons: [],
    }));
    const withParts = () =>
      detail({ review: { ...detail().review!, parts: structuredClone(parts) } });
    const firstName = () =>
      fixture.nativeElement.querySelector('input[maxlength="200"]') as HTMLInputElement;

    await answer(http, FILE, withParts());
    await type('input[maxlength="200"]', 'Lid');

    // Any newer answer brings new arrays, such as after accepting a tag.
    fixture.componentInstance['store']()!.set(withParts());
    await settle();

    expect(firstName().value).toBe('Lid');
  });

  it('sends the .gcode again with the same key after a lost answer', async () => {
    const sliced = `/api/v1/imports/uploads/files/one/sliced`;
    const file = new File(['G1'], 'knob.gcode', { lastModified: 1 });
    const drop = () => fixture.componentInstance['addSliced'](file);

    await answer(http, FILE, detail());
    void drop();
    await settle();

    const first = http.expectOne(sliced);

    first.error(new ProgressEvent('error'));
    await settle();

    expect(text()).not.toContain('wasn’t added');

    await press('Try now');

    const second = http.expectOne(sliced);

    expect(second.request.headers.get('Idempotency-Key')).toBe(
      first.request.headers.get('Idempotency-Key'),
    );
    second.flush(detail({ version: 2 }));
    await settle();
  });
});
