import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { FORM_SURFACES } from '../../../shared/ui/forms';
import { Surfaces } from '../../../shared/ui/surface';
import {
  cleanUpPage,
  find,
  settle,
  setUpSurfaces,
} from '../../../shared/ui/surface/surface-testing';
import { PrintResultForms } from '../../../shared/prints/result-form/print-result-forms';
import { Toasts } from '../../../shared/ui/toast';
import { ModelStore } from '../data/model-store';
import { ModelParts } from './model-parts';

const PART = {
  quantity: 1,
  kind: 'needed',
  version: 1,
  good_pieces: 0,
  failed_prints: 0,
  has_unknown_prints: false,
};

describe('the parts of a model', () => {
  it('says what is on each plate, and never guesses contents that are not known', async () => {
    const detail = {
      parts: [{ id: 'frame', revisions: [{ id: 'r1' }] }],
    };

    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([]), ModelStore],
    });

    TestBed.inject(ModelStore).modelId.set('m1');
    const fixture = TestBed.createComponent(ModelParts);

    fixture.componentRef.setInput('modelId', 'm1');
    fixture.componentRef.setInput('parts', {
      parts: [{ ...PART, id: 'frame', name: 'Frame' }],
      removed: [{ id: 'old', name: 'Clip', quantity: 1, kind: 'needed', version: 1 }],
    });
    TestBed.tick();
    TestBed.inject(HttpTestingController).expectOne('/api/v1/library/models/m1').flush(detail);

    const plate = { name: 'Plate 01', version: 1, unassigned_objects: [] };

    TestBed.inject(HttpTestingController)
      .expectOne('/api/v1/imports/models/m1/plates')
      .flush({
        plates: [
          {
            ...plate,
            plate_id: 'a',
            slicer_plate_id: '01',
            contents: [{ revision_id: 'r1', copies: 2 }],
            contents_known: true,
          },
          {
            ...plate,
            plate_id: 'b',
            slicer_plate_id: '02',
            name: 'Plate 02',
            contents: [],
            contents_known: false,
          },
        ],
      });
    await fixture.whenStable();

    TestBed.inject(HttpTestingController)
      .expectOne((request) => request.url === '/api/v1/printer/models/m1/prints')
      .flush({
        items: [{ plate_id: 'a', result: 'failed', ended_at: null }],
        offset: 0,
        total: 1,
      });
    await fixture.whenStable();

    const root = fixture.nativeElement as HTMLElement;
    const text = root.textContent!;
    const titles = [...root.querySelectorAll('section[aria-label="Plates"] h3')];

    expect(text).toContain('2 × Frame');
    expect(text).toContain('Not set');
    expect(text).toContain('Plate 01');
    expect(titles[0].closest('li')?.textContent).toContain('Failed');
    expect(titles[1].closest('li')?.textContent).not.toContain('Failed');
  });
});

describe('changing what is on a plate', () => {
  const PLATE = {
    plate_id: 'a',
    slicer_plate_id: '06',
    name: 'Plate 06',
    version: 1,
    contents_known: true,
    unassigned_objects: [] as string[],
  };

  let http: HttpTestingController;

  async function open(
    plate: object,
    detail: object | undefined,
    extraPlates: object[] = [],
    removed: object[] = [],
  ): Promise<HTMLElement> {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    await setUpSurfaces({
      providers: [
        {
          provide: ModelStore,
          useValue: {
            detail: { data: signal(detail) },
            page: { updatedAt: signal(null) },
            printerHistory: { data: signal(undefined) },
          },
        },
        { provide: FORM_SURFACES, useExisting: Surfaces },
      ],
    });
    http = TestBed.inject(HttpTestingController);

    const fixture = TestBed.createComponent(ModelParts);

    fixture.componentRef.setInput('modelId', 'm1');
    fixture.componentRef.setInput('parts', {
      parts: [
        { ...PART, id: 'hood', name: 'Hood' },
        { ...PART, id: 'holder', name: 'Nut holder', kind: 'optional' },
      ],
      removed,
    });
    document.querySelector('main')!.append(fixture.nativeElement);
    await settle();
    http
      .expectOne('/api/v1/imports/models/m1/plates')
      .flush({ plates: [{ ...PLATE, ...plate }, ...extraPlates] });
    await settle();

    return fixture.nativeElement as HTMLElement;
  }

  async function press(label: string): Promise<void> {
    const button = [...document.querySelectorAll<HTMLButtonElement>('button')].find(
      (one) => (one.getAttribute('aria-label') ?? one.textContent!.trim()) === label,
    );

    expect(button, label).toBeTruthy();
    button!.click();
    await settle();
  }

  const DETAIL = { parts: [{ id: 'hood', revisions: [{ id: 'r1' }] }] };

  afterEach(() => {
    cleanUpPage();
  });

  it('suggests a free name when a removed part already holds Part 3', async () => {
    await open({ contents: [] }, DETAIL, [], [{ ...PART, id: 'old', name: 'Part 3' }]);
    await press('Add a part');
    await press('Add part');

    expect(http.expectOne('/api/v1/library/models/m1/parts').request.body).toEqual({
      name: 'Part 4',
      quantity: 1,
      kind: 'needed',
    });
  });

  it('keeps the typed plate counts through a stale refusal and uses the refreshed version', async () => {
    await open({ contents: [{ revision_id: 'r1', copies: 1 }] }, DETAIL);
    await press('Change what is on Plate 06');

    const input = find('app-plate-contents-dialog input') as HTMLInputElement;
    input.value = '3';
    input.dispatchEvent(new Event('input'));
    await settle();
    await press('Save');

    const url = '/api/v1/catalogue/plates/a/contents';
    expect(document.querySelector('app-plate-contents-dialog')).not.toBeNull();
    http
      .expectOne(url)
      .flush(
        { code: 'changed_elsewhere', detail: 'The plate changed.', about_key: true },
        { status: 409, statusText: 'Conflict' },
      );
    await settle();
    http.expectOne('/api/v1/imports/models/m1/plates').flush({
      plates: [{ ...PLATE, version: 2, contents: [{ revision_id: 'r1', copies: 2 }] }],
    });
    await settle();

    expect(input.value).toBe('3');
    expect(document.querySelector('app-submit-summary')?.textContent).toContain(
      'Review the counts',
    );
    http.expectNone(url);
    await press('Save');
    expect(http.expectOne(url).request.body).toEqual({
      version: 2,
      contents: [{ part_id: 'hood', revision_id: null, copies: 3 }],
    });
  });

  it('opens the piece count on a reported older print and allows leaving it unknown', async () => {
    await open({ contents: [{ revision_id: 'r1', copies: 1 }] }, DETAIL);
    const result = vi
      .spyOn(TestBed.inject(PrintResultForms), 'open')
      .mockResolvedValue({ kind: 'cancelled' });
    await press('Change what is on Plate 06');
    await press('Save');
    http.expectOne('/api/v1/catalogue/plates/a/contents').flush({
      to_count: [
        { attempt_id: 'older', version: 2, result: 'partly_good' },
        { attempt_id: 'another', version: 1, result: 'partly_good' },
      ],
      prints_undo_id: null,
    });
    await settle();

    expect(result).toHaveBeenCalledOnce();
    expect(result).toHaveBeenCalledWith(
      { use: 'change', printId: 'older', version: 2, focus: 'pieces' },
      expect.any(HTMLElement),
    );
    http.expectNone((request) => request.url.includes('/printer/') && request.method !== 'GET');
  });

  it('keeps what is on the plate and isn’t a part of this model now', async () => {
    await open(
      {
        contents: [
          { revision_id: 'r1', copies: 1 },
          { revision_id: 'gone', copies: 1 },
        ],
      },
      DETAIL,
    );
    await press('Change what is on Plate 06');
    await press('Save');

    const saved = http.expectOne('/api/v1/catalogue/plates/a/contents');

    expect(saved.request.body.contents).toEqual([
      { part_id: 'hood', revision_id: null, copies: 1 },
      { part_id: null, revision_id: 'gone', copies: 1 },
    ]);
  });

  it('shows each plate once, with its figures and the way to attach a sliced file', async () => {
    const page = await open({ contents: [{ revision_id: 'r1', copies: 2 }] }, DETAIL);
    const figures = { figures: null, beside: [], project_questions: [], slice_first: null };

    http.expectOne('/api/v1/imports/models/m1/plate-figures').flush({
      plates: [{ ...figures, plate_id: 'a', number: '06', name: 'Plate 06' }],
      total: {},
    });
    http.expectOne('/api/v1/catalogue/models/m1/files').flush({ files: [] });
    await settle();

    expect(page.querySelectorAll('h3')).toHaveLength(1);
    const details = page.querySelector<HTMLDetailsElement>('app-plate-figure-list details')!;

    expect(details.open).toBe(false);
    expect(page.textContent).toContain('No estimate yet');
    expect(details.textContent).toContain('2 × Hood');
    expect(details.textContent).toContain('Change what is on it');
    expect(details.textContent).toContain('Attach sliced file');
  });

  it('counts an optional-only plate separately from the other plates', async () => {
    const page = await open(
      { contents: [{ revision_id: 'r1', copies: 1 }] },
      { parts: [...DETAIL.parts, { id: 'holder', revisions: [{ id: 'r2' }] }] },
      [{ ...PLATE, plate_id: 'b', contents: [{ revision_id: 'r2', copies: 1 }] }],
    );

    expect(page.querySelector('[aria-label="Plates"]')?.textContent).toContain(
      '1 plate, 1 optional',
    );
  });

  it('says that pieces that aren’t recognised count as named after saving', async () => {
    await open({ contents: [{ revision_id: 'r1', copies: 2 }], unassigned_objects: ['x'] }, DETAIL);
    await press('Change what is on Plate 06');

    expect(document.body.textContent).toContain('1 piece on this plate isn’t recognised');
  });

  it('doesn’t open before the revisions of the model are read', async () => {
    await open({ contents: [{ revision_id: 'r1', copies: 2 }] }, undefined);
    await press('Change what is on Plate 06');

    expect(document.querySelector('app-plate-contents-dialog')).toBeNull();
  });

  it('uses the refreshed library parts when retrying a change to one part', async () => {
    await open({ contents: [{ revision_id: 'r1', copies: 1 }] }, DETAIL);
    await press('More for Hood');
    find('[data-menu-stop="Change name, purpose or number"]').click();
    await settle();

    const name = find('app-part-values-dialog input[type="text"]') as HTMLInputElement;
    name.value = 'Tall hood';
    name.dispatchEvent(new Event('input'));
    await settle();
    await press('Save');

    const url = '/api/v1/catalogue/models/m1/parts';
    http
      .expectOne(url)
      .flush(
        { code: 'changed_elsewhere', detail: 'The parts changed.', about_key: true },
        { status: 409, statusText: 'Conflict' },
      );
    await settle();
    http.expectOne('/api/v1/library/models/m1').flush({
      parts: [
        { id: 'hood', name: 'Hood', quantity: 3, version: 2, kind: 'needed' },
        { id: 'holder', name: 'Nut holder', quantity: 2, version: 3, kind: 'optional' },
      ],
    });
    await settle();

    expect(http.expectOne(url).request.body.parts).toMatchObject([
      { id: 'hood', name: 'Tall hood', quantity: 3, version: 2, kind: 'needed' },
      { id: 'holder', name: 'Nut holder', quantity: 2, version: 3, kind: 'optional' },
    ]);
  });

  it('undoes the prints that were filled in along with the plate', async () => {
    await open({ contents: [], contents_known: false }, DETAIL);

    const toasts = vi.spyOn(TestBed.inject(Toasts), 'success');

    await press('Change what is on Plate 06');
    const input = find('app-plate-contents-dialog input') as HTMLInputElement;

    input.value = '1';
    input.dispatchEvent(new Event('input'));
    input.dispatchEvent(new Event('change'));
    await settle();
    await press('Save');
    http
      .expectOne('/api/v1/catalogue/plates/a/contents')
      .flush({ event_id: 'e1', prints_undo_id: 'p1', to_count: [] });
    await settle();

    toasts.mock.calls.at(-1)![1]!.action!.run();
    await settle();

    const prints = http.expectOne('/api/v1/printer/undo');

    expect(prints.request.body).toEqual({ undo_id: 'p1' });
    prints.flush({});
    await settle();
    http.expectOne('/api/v1/library/undo/e1').flush({});
    await settle();

    expect(toasts.mock.calls.at(-1)![0]).toBe('Undone');
  });
});
