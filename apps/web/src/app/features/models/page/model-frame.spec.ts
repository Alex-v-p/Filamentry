import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { By } from '@angular/platform-browser';
import { provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { afterEach, describe, expect, it } from 'vitest';

import { settle as settleSave } from '../../../shared/ui/surface/surface-testing';
import { ModelStore } from '../data/model-store';
import { modelsRoutes } from '../models.routes';
import { ModelFrame } from './model-frame';

const PAGE = '/api/v1/catalogue/models/m1/page';

const DETAIL = '/api/v1/library/models/m1';

const revision = {
  id: 'b',
  part_id: 'p',
  label: 'b',
  note: null,
  version: 1,
  added_at: '2026-01-12T12:00:00Z',
  is_in_use: true,
  status: 'not_checked',
  fit: null,
  size: { value: null, per_plate: [], origin: null, measured: null, file_has_unit: false },
  prints: 0,
  prints_good: 0,
  prints_failed: 0,
  prints_cancelled: 0,
  last_print_material: null,
  has_file: false,
  view_file_id: null,
  view_stored_file_id: null,
  in_use_after_deleting: null,
  delete_refusal: 'last_revision',
  plates: null,
};

const page = {
  model: {
    id: 'm1',
    name: 'Sleeve',
    version: 1,
    basis: 'x',
    description: null,
    description_origin: null,
    notes: null,
    creator: null,
    licence: null,
    other_names: [],
    collections: [],
    tags: [],
    own_tags_only: false,
    links: [
      {
        id: 's1',
        url: 'https://example.com/sleeve',
        label: null,
        version_text: null,
        not_working_since: null,
      },
    ],
    related: [],
    same_file: [],
    is_favourite: false,
    is_archived: false,
    is_demo: false,
    is_simple: true,
    only_part_id: 'p',
  },
  shown: 'b',
  in_use: 'b',
  owner_chose: false,
  rev_missing: false,
  revisions: [revision],
  size: null,
  material: null,
  parts: null,
  next_revision_label: 'c',
  has_good_print: false,
  can: { print_again: 'no_file', archive: null, delete_revision: 'last_revision' },
  button: 'plan_a_print',
};

const detail = {
  id: 'm1',
  files: [],
  parts: [{ revisions: [{ label: 'b', prints: [] }] }],
  prints_with_unknown_contents: [],
};

describe('the model page', () => {
  let http: HttpTestingController;

  let harness: RouterTestingHarness;

  async function open(url: string): Promise<HTMLElement> {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter(modelsRoutes)],
    });
    http = TestBed.inject(HttpTestingController);
    harness = await RouterTestingHarness.create(url);
    await settle();

    return harness.routeNativeElement!;
  }

  async function settle(): Promise<void> {
    await harness.fixture.whenStable();
    harness.detectChanges();
  }

  async function answer(url: string, body: object, status = 200): Promise<void> {
    const request = http.expectOne((one) => one.url === url);

    request.flush(body, { status, statusText: status === 200 ? 'OK' : 'Error' });
    await settle();
  }

  const text = () => harness.fixture.nativeElement.textContent as string;

  afterEach(() => TestBed.resetTestingModule());

  it('shows the model and never asks the address of a stored link', async () => {
    await open('/m1');
    await answer(PAGE, page);
    await answer(DETAIL, detail);

    expect(text()).toContain('Sleeve');
    expect(text()).toContain('Revision b');
    expect(http.match((one) => one.url.includes('example.com'))).toHaveLength(0);
  });

  it('has one way to print, and one to each kind of file', async () => {
    await open('/m1');
    await answer(PAGE, page);
    await answer(DETAIL, detail);

    const ways = [...harness.fixture.nativeElement.querySelectorAll('a, button')].map((way) =>
      way.textContent!.trim(),
    );

    // Quick rules 1 and 2 allow an intention before the first file.
    expect(ways.filter((way) => way === 'Print next')).toHaveLength(1);
    expect(ways).toContain('Add to queue');
    expect(ways).toContain('Log a print');
    expect(ways.filter((way) => way === 'Add a revision')).toHaveLength(1);
  });

  it('moves a model to the front in one tap, even before a file exists', async () => {
    const view = await open('/m1');
    await answer(PAGE, page);
    await answer(DETAIL, detail);
    const next = [...view.querySelectorAll('button')].find(
      (b) => b.textContent?.trim() === 'Print next',
    )!;
    next.click();
    next.click();
    await settle();
    const queued = http.expectOne('/api/v1/planner/queue');
    expect(queued.request.body).toMatchObject({ model_id: 'm1', priority: 'next', mode: 'reuse' });
    queued.flush({
      item_id: 'q',
      project_id: null,
      run_ids: [],
      missing_part_ids: ['p'],
      state: 'waiting',
      reasons: ['Needs a file.'],
      version: 1,
    });
    await settleSave();
    harness.detectChanges();
    http.expectNone('/api/v1/planner/queue');
    expect(text()).toContain('Needs a file.');
  });

  it('keeps the page when only the prints fail to load', async () => {
    await open('/m1');
    await answer(PAGE, page);
    await answer(DETAIL, {}, 500);

    expect(text()).toContain('Sleeve');
    expect(text()).toContain('didn’t load');
  });

  it('keeps the data of the model before apart when another one opens', async () => {
    await open('/m1');
    await answer(PAGE, page);
    await answer(DETAIL, detail);

    const before = harness.fixture.debugElement.query(By.directive(ModelFrame));
    const store = before.injector.get(ModelStore);

    await harness.navigateByUrl('/m2');
    await settle();
    await answer(PAGE.replace('m1', 'm2'), {
      ...page,
      model: { ...page.model, id: 'm2', name: 'Collar' },
    });

    expect(text()).toContain('Collar');
    expect(text()).not.toContain('Sleeve');
    expect(store.modelId()).toBe('m1');
    expect(store.data()!.model.name).toBe('Sleeve');
  });

  it('says that a model that is gone cannot be found', async () => {
    await open('/m1');
    await answer(PAGE, { code: 'not_found', detail: 'No such model.' }, 404);

    expect(text()).toContain('We can’t find this model');
  });

  it('asks only for the revision that the address names', async () => {
    await open('/m1?rev=b');

    const request = http.expectOne((one) => one.url === PAGE);

    expect(request.request.params.get('rev')).toBe('b');
  });

  it('keeps the revision filter of the history out of the page itself', async () => {
    await open('/m1/prints?rev=b');

    const request = http.expectOne((one) => one.url === PAGE);

    expect(request.request.params.has('rev')).toBe(false);
  });

  const several = {
    ...page,
    shown: null,
    in_use: null,
    parts: {
      parts: [
        {
          id: 'p',
          name: 'Lid',
          quantity: 1,
          kind: 'needed',
          version: 1,
          in_use: 'b',
          in_use_label: 'b',
          owner_chose: false,
          status: 'not_checked',
          good_pieces: 0,
          failed_prints: 0,
          has_unknown_prints: false,
          filaments: null,
          shares_colour: false,
          next_revision_label: 'c',
        },
      ],
      removed: [],
    },
  };

  const wholeFile = {
    id: 'f1',
    stored_file_id: 's9',
    revision_id: null,
    display_name: 'box.3mf',
    role: 'model',
    size_bytes: 10,
    sha256: 'x',
    missing_since: null,
    size_mm: { x: '1', y: '1', z: '1' },
    unit: 'mm',
    unit_provenance: null,
    parse_problem: null,
  };

  it.each([
    ['the shape of a part', { view_file_id: 'f2', view_stored_file_id: 's2' }, [], 's2'],
    ['the file of the whole model', {}, [wholeFile], 's9'],
  ])('shows %s for a model with several parts', async (_, view, files, storedFileId) => {
    await open('/m1');
    await answer(PAGE, { ...several, revisions: [{ ...revision, ...view }] });
    await answer(DETAIL, { ...detail, files });

    const viewer = harness.fixture.debugElement.query(By.css('app-model-view'));

    expect(viewer.componentInstance.source().fileId).toBe(storedFileId);
    expect(text()).not.toContain('No shape');
  });

  it('says why a model with several parts has nothing to show', async () => {
    await open('/m1');
    await answer(PAGE, several);
    await answer(DETAIL, detail);

    expect(text()).toContain('None of its parts has a file with a shape.');
  });
});
