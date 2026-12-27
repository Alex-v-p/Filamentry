import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { afterEach, describe, expect, it } from 'vitest';

import { ModelDraft, ModelDraftStore } from './model-draft';

const DRAFT = {
  id: 'd1',
  model_id: 'm1',
  version: 3,
  outcome_key: 'k1',
  draft: {},
  files: [],
  questions: [],
  outcomes: [],
  revisions: [],
  can_save: true,
  waiting_for: [],
  ticks_cleared: false,
} as unknown as ModelDraft;

describe('the draft of files that are being added', () => {
  function storeWithDraft() {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), ModelDraftStore],
    });

    const store = TestBed.inject(ModelDraftStore);

    store.draft.set(DRAFT);

    return { store, http: TestBed.inject(HttpTestingController) };
  }

  afterEach(() => TestBed.inject(HttpTestingController).verify());

  it('saves nothing when the outcome changed, and shows the new one', async () => {
    const { store, http } = storeWithDraft();
    const saving = store.save(null);

    const request = http.expectOne('/api/v1/imports/model-drafts/d1/save');

    expect(request.request.body).toEqual({ version: 3, outcome_key: 'k1', revision: null });
    request.flush({ code: 'outcome_changed' }, { status: 409, statusText: 'Conflict' });

    expect(await saving).toBe(false);
    expect(store.isOutcomeChanged()).toBe(true);
  });

  it('asks for nothing to be dropped when no file was ever chosen', () => {
    const { store } = storeWithDraft();

    store.destroy();
  });

  const PATCH_URL = '/api/v1/imports/model-drafts/d1';

  const tick = () => new Promise((resolve) => setTimeout(resolve));

  it('sends one change at a time, and saves after the last one', async () => {
    const { store, http } = storeWithDraft();

    void store.change((answers) => ({ revision: { ...answers.revision, label: 'B' } }));
    void store.change((answers) => ({ revision: { ...answers.revision, use_now: false } }));
    const saving = store.save(null);

    await tick();

    const first = http.expectOne(PATCH_URL);

    first.flush({ ...DRAFT, version: 4, draft: { revision: { label: 'B' } } });
    await tick();

    const second = http.expectOne(PATCH_URL);

    expect(second.request.body.version).toBe(4);
    expect(second.request.body.changes).toEqual({ revision: { label: 'B', use_now: false } });
    second.flush({ ...DRAFT, version: 5, outcome_key: 'k5' });
    await tick();

    const save = http.expectOne('/api/v1/imports/model-drafts/d1/save');

    expect(save.request.body).toEqual({ version: 5, outcome_key: 'k5', revision: null });
    save.flush({});

    expect(await saving).toBe(true);
  });

  it('shows a change at once, takes it back when refused, and then adds nothing', async () => {
    const { store, http } = storeWithDraft();

    void store.change({ left_out_files: ['f1'] });

    expect(store.answers()?.left_out_files).toEqual(['f1']);

    const saving = store.save(null);

    await tick();
    http
      .expectOne(PATCH_URL)
      .flush({ code: 'conflict', detail: 'No.' }, { status: 409, statusText: 'Conflict' });
    await tick();
    // No draft was begun, so there is nothing to read again.

    expect(await saving).toBe(false);
    expect(store.answers()?.left_out_files).toBeUndefined();
    expect(store.problem()).toBe('No.');
  });
});
