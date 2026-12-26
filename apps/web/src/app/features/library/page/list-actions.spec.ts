/** A collection and a saved search have their actions on their own page (boards G36 and G50). */
import { Provider } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { Connection } from '../../../core/shell/connection';
import { DEVICE_STORAGE } from '../data/device-storage';
import { openFilteredPage, onPhone, removeOverlays } from '../filters/filtered-page-testing';
import { memoryStorage, model, savedFilters } from '../data/library-testing';
import { ListActions } from './list-actions';

const collection = { id: 'c1', name: 'Workshop', models: 1, version: 1 };

const contents = {
  collections: [collection],
  counts: { all_models: 1, archived: 0, favourites: 0, recently_opened: 0, tags: 0 },
  saved_searches: [],
};

describe('the actions of a list', () => {
  afterEach(() => {
    localStorage.clear();
    removeOverlays();
  });

  async function openCollection(providers: Provider[] = []) {
    const page = await openFilteredPage('/collections/c1', providers);

    await page.answer('/api/v1/catalogue/contents', contents);
    await page.list([model()]);

    return page;
  }

  const phoneBar = (page: Awaited<ReturnType<typeof openFilteredPage>>) =>
    page.harness.routeDebugElement!.injector.get(ListActions).phoneBar();

  const button = (name: string) =>
    [...document.querySelectorAll<HTMLButtonElement>('button')].find(
      (one) => (one.getAttribute('aria-label') ?? one.textContent?.trim()) === name,
    );

  it('puts the menu and "Add models" beside the title of a filled collection', async () => {
    const page = await openCollection();

    expect(button('Add models')).toBeDefined();

    button('More for Workshop')!.click();
    page.harness.detectChanges();

    expect(page.text()).toContain('Delete collection');
  });

  it('puts both in the bar of a phone, with a back arrow', async () => {
    const bar = phoneBar(await openCollection([onPhone]));

    expect(bar.kind).toBe('inside');
    expect(bar.actions!.map((action) => action.label)).toEqual(['Add models', 'More for Workshop']);
  });

  const saved = {
    id: 's1',
    name: 'Black ones',
    version: 1,
    filters: savedFilters({ colours: ['Black'] }),
    lost_filters: [],
  };

  it('puts the menu of a saved search in the bar of a phone', async () => {
    const page = await openFilteredPage('/searches/s1', [onPhone]);

    await page.answer('/api/v1/library/saved-searches', [saved]);

    expect(phoneBar(page).actions!.map((action) => action.label)).toEqual(['More for Black ones']);
  });

  it('puts the menu beside the title of a saved search with search words', async () => {
    const page = await openFilteredPage('/searches/s1');
    const withWords = { ...saved, filters: savedFilters({ text: 'comb' }) };

    await page.answer('/api/v1/library/saved-searches', [withWords]);
    await page.list([model()]);

    const more = await vi.waitFor(() => {
      page.harness.detectChanges();

      const found = button('More for Black ones');

      expect(found).toBeDefined();

      return found!;
    });

    more.click();
    page.harness.detectChanges();

    expect(page.text()).toContain('Rename');
  });

  it('opens a kept saved search, with its menu, when the server can’t be reached', async () => {
    const white = { material: 'PLA', colour_name: 'White', colour_hex: null };
    const stored = {
      models: [model(), model({ id: 'hook', name: 'Hook', filaments: [white] })],
      contents: null,
      tags: {},
      searches: [saved],
      savedAt: 0,
    };
    const page = await openFilteredPage('/searches/s1', [
      { provide: DEVICE_STORAGE, useValue: memoryStorage(stored).storage },
    ]);
    const request = await page.sent('/api/v1/library/saved-searches');
    const connection = TestBed.inject(Connection);

    request.error(new ProgressEvent('error'));
    connection.missed();
    connection.missed();

    await vi.waitFor(() => {
      page.harness.detectChanges();

      const links = page.harness.routeNativeElement!.querySelectorAll('[data-model-link]');

      expect([...links].map((link) => link.textContent?.trim())).toEqual(['Cable comb']);
    });

    expect(button('More for Black ones')).toBeDefined();
  });

  it('keeps the saved searches on this device once they were read', async () => {
    const memory = memoryStorage();
    const page = await openFilteredPage('/searches/s1', [
      { provide: DEVICE_STORAGE, useValue: memory.storage },
    ]);

    await page.answer('/api/v1/library/saved-searches', [saved]);
    await page.list([model()]);

    await vi.waitFor(() => expect(memory.stored()?.searches).toEqual([saved]));
  });
});
