import { HttpTestingController } from '@angular/common/http/testing';
import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { Connection } from '../../../core/shell/connection';
import { FORM_SURFACES } from '../../../shared/ui/forms';
import { Surfaces } from '../../../shared/ui/surface';
import { cleanUpPage, find, settle } from '../../../shared/ui/surface/surface-testing';
import { model } from '../data/library-testing';
import {
  CHANGED_ELSEWHERE,
  answer,
  press,
  setUpOrganise,
  toastText,
  type,
} from '../select/organise-testing';
import { NamedThings } from '../tags/named-things';
import { CollectionDialogs } from './collection-dialogs';

const COLLECTIONS = '/api/v1/library/collections';

const STORAGE = {
  id: 'storage',
  name: 'Storage',
  version: 1,
  models: 1,
  last_used_at: '2026-01-01T00:00:00Z',
};

const changed = { id: 'storage', event_id: 'event-1', models: 1 };

describe('the menu of a collection', () => {
  const isOffline = signal(false);
  let http: HttpTestingController;

  beforeEach(async () => {
    sessionStorage.clear();
    isOffline.set(false);
    http = await setUpOrganise([
      { provide: Connection, useValue: { isOffline, restored: signal(0) } },
      // As in app.config.ts, for the choice of the merge.
      { provide: FORM_SURFACES, useExisting: Surfaces },
    ]);
  });

  afterEach(cleanUpPage);

  async function choose(entry: string): Promise<void> {
    TestBed.inject(CollectionDialogs).openMenu(STORAGE, find('#opener'));
    await settle();
    find(`[data-menu-stop="${entry}"]`).click();
    await settle();
  }

  it('renames to the typed name, also after another device saved first', async () => {
    await choose('Rename');
    await type('app-text-field input', 'Boxes');
    await press('Rename');
    await answer(http, `${COLLECTIONS}/storage`, CHANGED_ELSEWHERE, 409);
    await answer(http, COLLECTIONS, [{ ...STORAGE, version: 2 }]);

    expect(http.expectOne(`${COLLECTIONS}/storage`).request.body).toEqual({
      name: 'Boxes',
      version: 2,
    });
  });

  it('says that the one model of a deleted collection is still there', async () => {
    await choose('Delete collection');
    await answer(http, `${COLLECTIONS}/storage`, changed);

    expect(toastText()).toContain('Its 1 model is still here');
  });

  it('adds the ticked models in one request', async () => {
    TestBed.inject(CollectionDialogs).addModels(STORAGE, find('#opener'));
    await answer(http, '/api/v1/catalogue/models', {
      items: [model({ id: 'comb', name: 'comb' })],
      total: 1,
      offset: 0,
      limit: 200,
    });
    find('input[type=checkbox]').click();
    await settle();
    const search = find('app-add-models-dialog input[type="search"]') as HTMLInputElement;
    expect(search.form).toBeNull();
    search.value = 'clip';
    search.dispatchEvent(new Event('input'));
    const enter = new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true });
    search.dispatchEvent(enter);
    expect(enter.defaultPrevented).toBe(true);
    http.expectNone('/api/v1/library/bulk/collections');
    await answer(http, '/api/v1/catalogue/models', { items: [], total: 0, offset: 0, limit: 200 });

    await press('Add 1 model');

    expect(http.expectOne('/api/v1/library/bulk/collections').request.body).toEqual({
      model_ids: ['comb'],
      add: ['storage'],
      remove: [],
    });
  });

  it('explains an empty selection at Add and focuses the model search', async () => {
    TestBed.inject(CollectionDialogs).addModels(STORAGE, find('#opener'));
    await answer(http, '/api/v1/catalogue/models', {
      items: [model({ id: 'comb', name: 'comb' })],
      total: 1,
      offset: 0,
      limit: 200,
    });

    await press('Add models');

    expect(find('app-add-models-dialog app-submit-summary').textContent).toContain(
      'Tick a model first.',
    );
    expect(document.activeElement).toBe(find('app-add-models-dialog input[type="search"]'));
    http.expectNone('/api/v1/library/bulk/collections');
  });

  it('explains the missing merge destination on the first tap', async () => {
    const desk = { ...STORAGE, id: 'desk', name: 'Desk' };
    TestBed.inject(NamedThings).merge('collection', STORAGE, [STORAGE, desk]);
    await settle();

    await press('Merge');

    expect(find('app-merge-dialog app-submit-summary').textContent).toContain(
      'Choose a collection.',
    );
    expect(document.activeElement).toBe(find('app-merge-dialog [aria-haspopup]'));
    http.expectNone(`${COLLECTIONS}/storage/merge`);
  });

  it('merges into the chosen collection', async () => {
    const desk = { ...STORAGE, id: 'desk', name: 'Desk' };

    TestBed.inject(NamedThings).merge('collection', STORAGE, [STORAGE, desk]);
    await settle();
    find('app-merge-dialog [aria-haspopup]').click();
    await settle();
    find('[role=option]').click();
    await settle();
    await press('Merge');

    expect(http.expectOne(`${COLLECTIONS}/storage/merge`).request.body).toEqual({
      into_id: 'desk',
    });
  });

  it('offers nothing that saves without a connection', async () => {
    isOffline.set(true);
    TestBed.inject(CollectionDialogs).openMenu(STORAGE, find('#opener'));
    await settle();

    for (const text of ['Rename', 'Merge into another collection', 'Delete collection']) {
      expect(find(`[data-menu-stop="${text}"]`).getAttribute('aria-disabled')).toBe('true');
    }
  });
});
