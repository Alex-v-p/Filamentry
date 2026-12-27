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
});
