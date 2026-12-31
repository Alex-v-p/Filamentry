import { HttpTestingController } from '@angular/common/http/testing';
import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { PendingSaves } from '../../../core/saves/pending-saves';
import { UnsavedToast } from '../../../shared/ui/toast/unsaved-toast';
import { Connection } from '../../../core/shell/connection';
import {
  cleanUpPage,
  find,
  press as pressKey,
  settle,
} from '../../../shared/ui/surface/surface-testing';
import { question, savedFilters } from '../data/library-testing';
import { LibraryStore } from '../data/library-store';
import {
  CHANGED_ELSEWHERE,
  answer,
  button,
  loseAnswer,
  press,
  setUpOrganise,
  type,
} from '../select/organise-testing';
import { SaveSearch } from './save-search';

const SEARCHES = '/api/v1/library/saved-searches';

const search = (version: number, q: string) => ({
  id: 'search-1',
  name: 'Cables',
  version,
  filters: savedFilters({ creators: [q] }),
  lost_filters: [],
});

describe('the menu of a saved search', () => {
  const isOffline = signal(false);
  let http: HttpTestingController;

  beforeEach(async () => {
    sessionStorage.clear();
    isOffline.set(false);
    http = await setUpOrganise([
      { provide: Connection, useValue: { isOffline, restored: signal(0) } },
    ]);
    TestBed.inject(LibraryStore).open();
    await answer(http, SEARCHES, [search(1, 'cable')]);
  });

  afterEach(cleanUpPage);

  async function openMenu(): Promise<void> {
    TestBed.inject(SaveSearch).openMenu('search-1', find('#opener'));
    await settle();
  }

  it('renames without undoing filters that another device saved', async () => {
    await openMenu();
    find('[data-menu-stop="Rename"]').click();
    await settle();
    await type('app-text-field input', 'Wires');
    await press('Rename');
    await answer(http, `${SEARCHES}/search-1`, CHANGED_ELSEWHERE, 409);
    await answer(http, SEARCHES, [search(2, 'wire')]);

    expect(http.expectOne(`${SEARCHES}/search-1`).request.body).toEqual({
      name: 'Wires',
      version: 2,
      filters: savedFilters({ creators: ['wire'] }),
    });
  });

  it('keeps the filters of the other device when an unsaved rename is opened again', async () => {
    TestBed.inject(UnsavedToast);
    await openMenu();
    find('[data-menu-stop="Rename"]').click();
    await settle();
    await type('app-text-field input', 'Wires');
    await press('Rename');
    await answer(http, `${SEARCHES}/search-1`, CHANGED_ELSEWHERE, 409);
    await answer(http, SEARCHES, [search(2, 'wire')]);
    await loseAnswer(http, `${SEARCHES}/search-1`);
    pressKey('Escape');
    await settle();
    void TestBed.inject(PendingSaves).lookUpNow();
    await settle();
    http.expectOne((request) => request.url.endsWith('/outcome')).flush({ state: 'closed' });
    await settle();
    await press('Open again');
    await press('Rename');

    expect(http.expectOne(`${SEARCHES}/search-1`).request.body).toEqual({
      name: 'Wires',
      version: 2,
      filters: savedFilters({ creators: ['wire'] }),
    });
  });

  it('saves the words and filters of the page under the typed name', async () => {
    TestBed.inject(SaveSearch).save(question({ q: 'hook' }), find('#opener'));
    await settle();
    await type('app-text-field input', 'Hooks');
    await press('Save');

    expect(http.expectOne(SEARCHES).request.body).toEqual({
      name: 'Hooks',
      filters: expect.objectContaining({ text: 'hook' }),
    });
  });

  it('offers nothing that saves without a connection', async () => {
    isOffline.set(true);
    await openMenu();

    for (const text of ['Rename', 'Save my changes', 'Delete saved search']) {
      const entry = find(`[data-menu-stop="${text}"]`);

      expect(entry.getAttribute('aria-disabled')).toBe('true');
      expect(entry.textContent).toContain('Needs a connection');
    }

    expect(() => button('Undo')).toThrow();
  });
});
