import { HttpTestingController } from '@angular/common/http/testing';
import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { Connection } from '../../../core/shell/connection';
import { cleanUpPage, find, settle } from '../../../shared/ui/surface/surface-testing';
import { savedFilters } from '../data/library-testing';
import { LibraryStore } from '../data/library-store';
import {
  CHANGED_ELSEWHERE,
  answer,
  button,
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
