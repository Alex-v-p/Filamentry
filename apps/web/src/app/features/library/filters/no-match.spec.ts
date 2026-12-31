/** What taking one filter off brings, when no model has all of them (boards G35 and G78). */
import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { Connection } from '../../../core/shell/connection';
import { DEVICE_STORAGE } from '../data/device-storage';
import { memoryStorage, model } from '../data/library-testing';
import { openFilteredPage, removeOverlays } from './filtered-page-testing';

type Page = Awaited<ReturnType<typeof openFilteredPage>>;

describe('filters without a result', () => {
  afterEach(() => {
    localStorage.clear();
    removeOverlays();
  });

  const removals = (page: Page) => {
    page.harness.detectChanges();

    return [...page.harness.routeNativeElement!.querySelectorAll('app-filter-no-match li')];
  };

  const buttonNames = (page: Page) =>
    removals(page).map((row) => row.querySelector('button')!.getAttribute('aria-label'));

  it('names the tag that is taken off', async () => {
    const page = await openFilteredPage('/?tag=t1');

    await page.list([]);
    await page.list([model()]);

    // More than one part of the page asks for the tags, not all at the same moment.
    await vi.waitFor(() => {
      TestBed.inject(HttpTestingController)
        .match('/api/v1/library/tags')
        .forEach((request) => request.flush({ tags: [{ id: 't1', name: 'bike' }] }));

      expect(buttonNames(page)).toEqual(['Remove “bike”']);
    });
  });

  it('says from the models on this device what a removal brings, without the server', async () => {
    const stored = {
      models: [model({ name: 'Cable comb' })],
      contents: null,
      tags: {},
      savedAt: 0,
    };
    const page = await openFilteredPage('/?material=PETG&proven=1', [
      { provide: DEVICE_STORAGE, useValue: memoryStorage(stored).storage },
    ]);
    const connection = TestBed.inject(Connection);

    connection.missed();
    connection.missed();

    // Without the material nothing would match either, so only the other one is offered.
    await vi.waitFor(() => expect(removals(page)).toHaveLength(1));

    expect(removals(page)[0].textContent).toContain('1 model: Cable comb');
  });
});
