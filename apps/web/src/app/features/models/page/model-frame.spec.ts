import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { afterEach, describe, expect, it } from 'vitest';

import { modelsRoutes } from '../models.routes';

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

  const buttons = () =>
    [...harness.fixture.nativeElement.querySelectorAll('button')].map((button: HTMLButtonElement) =>
      button.textContent!.trim(),
    );

  afterEach(() => TestBed.resetTestingModule());

  it('shows the model and never asks the address of a stored link', async () => {
    await open('/m1');
    await answer(PAGE, page);
    await answer(DETAIL, detail);

    expect(text()).toContain('Sleeve');
    expect(text()).toContain('Revision b');
    expect(http.match((one) => one.url.includes('example.com'))).toHaveLength(0);
  });

  it('has no button for what is not built yet', async () => {
    await open('/m1');
    await answer(PAGE, page);
    await answer(DETAIL, detail);

    for (const name of ['Plan a print', 'Print again', 'Add a revision', 'Add file']) {
      expect(buttons()).not.toContain(name);
    }
  });

  it('keeps the page when only the prints fail to load', async () => {
    await open('/m1');
    await answer(PAGE, page);
    await answer(DETAIL, {}, 500);

    expect(text()).toContain('Sleeve');
    expect(text()).toContain('didn’t load');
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
});
