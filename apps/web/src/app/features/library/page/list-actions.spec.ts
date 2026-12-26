/** A collection and a saved search have their actions on their own page (boards G36 and G50). */
import { Provider } from '@angular/core';

import { openFilteredPage, onPhone, removeOverlays } from '../filters/filtered-page-testing';
import { model, savedFilters } from '../data/library-testing';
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

  it('opens a kept saved search, with its menu, when the server can’t be reached', async () => {
    const saved = {
      id: 's1',
      name: 'Black ones',
      version: 1,
      filters: savedFilters({ colours: ['Black'] }),
      lost_filters: [],
    };
    const page = await openFilteredPage('/searches/s1', [onPhone]);
    const request = await page.sent('/api/v1/library/saved-searches');

    request.flush([saved]);
    page.harness.detectChanges();

    expect(phoneBar(page).actions!.map((action) => action.label)).toEqual(['More for Black ones']);
  });
});
