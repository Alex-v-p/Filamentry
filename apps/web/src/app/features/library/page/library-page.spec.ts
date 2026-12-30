import { Location } from '@angular/common';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideLocationMocks } from '@angular/common/testing';
import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, Routes, provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { Connection } from '../../../core/shell/connection';
import { ShellSearch } from '../../../core/shell/shell-search';
import { PRINTER_STATUS_SOURCE } from '../../../core/shell/shell-sources';
import { Toasts } from '../../../shared/ui/toast';
import { DEVICE_STORAGE, StoredLibrary } from '../data/device-storage';
import { LibraryAddress } from '../data/library-address';
import { LibraryStore, REFRESH_AFTER_MS } from '../data/library-store';
import { memoryStorage, model, savedFilters } from '../data/library-testing';
import { libraryRoutes } from '../library.routes';
import { RETRY_MS } from './library-page';

@Component({ template: '' })
class ModelPage {}

const routes: Routes = [...libraryRoutes, { path: 'models/:id', component: ModelPage }];

/** Two models as the device kept them, one of them a favourite. */
const keptLibrary = (): StoredLibrary => ({
  models: [
    model({ id: 'comb', name: 'Cable comb', favourite: true }),
    model({ id: 'hook', name: 'Headphone hook' }),
  ],
  contents: null,
  tags: {},
  savedAt: Date.now(),
});

const many = (count: number) =>
  Array.from({ length: count }, (_, index) => model({ id: `m${index}`, name: `Model ${index}` }));

describe('LibraryPage', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
    localStorage.clear();
  });

  async function open(url: string, kept: StoredLibrary | null = null) {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter(routes),
        provideLocationMocks(),
        { provide: DEVICE_STORAGE, useValue: memoryStorage(kept).storage },
        { provide: PRINTER_STATUS_SOURCE, useValue: () => undefined },
      ],
    });

    const harness = await RouterTestingHarness.create(url);
    const http = TestBed.inject(HttpTestingController);
    const router = TestBed.inject(Router);

    // The page is a new element after every change of route.
    const page = () => harness.routeNativeElement!;

    router.setUpLocationChangeListener();

    /** Waits for the request of a path and answers it. */
    const answer = async (path: string, body: object | null) => {
      const request = await vi.waitFor(() => {
        const [found] = http.match((sent) => sent.url === path).filter((sent) => !sent.cancelled);

        expect(found).toBeDefined();

        return found;
      });

      request.flush(body);
      harness.detectChanges();

      return request.request;
    };

    const fail = async (path: string, status: number) => {
      const request = await vi.waitFor(() => {
        const [found] = http.match((sent) => sent.url === path).filter((sent) => !sent.cancelled);

        expect(found).toBeDefined();

        return found;
      });

      request.flush(null, { status, statusText: 'Failed' });
      harness.detectChanges();
    };

    const contents = (all: number, archived = 0) =>
      answer('/api/v1/catalogue/contents', {
        counts: { all_models: all, archived, favourites: 0, recently_opened: 0, tags: 0 },
        collections: [],
        saved_searches: [],
      });

    const list = (items: ReturnType<typeof model>[], total = items.length) =>
      answer('/api/v1/catalogue/models', { items, total, limit: 24, offset: 0, search: null });

    const click = (selector: string) => {
      page().querySelector<HTMLElement>(selector)!.click();
      harness.detectChanges();
    };

    /** The sort menu is another slice's; the page's address is what it calls. */
    const address = () => harness.routeDebugElement!.injector.get(LibraryAddress);

    return { harness, page, http, answer, fail, contents, list, click, address, router };
  }

  const names = (page: HTMLElement) =>
    [...page.querySelectorAll('[data-model-link]')].map((link) => link.textContent?.trim());

  const showMore = (page: HTMLElement) =>
    [...page.querySelectorAll('button')].find((button) => button.textContent?.includes('more'))!;

  it('shows the models in the order of the answer', async () => {
    const { page, list, contents } = await open('/');

    await list([model({ id: 'b', name: 'Bracket' }), model({ id: 'a', name: 'Adapter' })]);
    await contents(2);

    await vi.waitFor(() => expect(names(page())).toEqual(['Bracket', 'Adapter']));
  });

  it('puts the first pictured model in the large slot', async () => {
    const { page, list, contents } = await open('/');
    const [first, second, third, fourth] = many(4);

    await contents(4);
    await list([
      first,
      { ...second, preview_state: 'ready', preview_file_id: 'pic' },
      third,
      fourth,
    ]);

    const tiles = [...page().querySelectorAll('app-tile-grid app-model-tile')];

    expect(
      tiles.map((tile) => tile.querySelector('[data-model-link]')?.getAttribute('data-model-link')),
    ).toEqual([second.id, first.id, third.id, fourth.id]);
    expect(tiles.filter((tile) => tile.classList.contains('col-span-2'))).toEqual([tiles[0]]);
    expect(tiles[0].querySelector('app-model-preview img')).not.toBeNull();
  });

  it('selects a range in the displayed order when the pictured tile is promoted', async () => {
    const { page, list, contents, harness } = await open('/');
    const [first, second, third, fourth] = many(4);

    await contents(4);
    await list([
      first,
      second,
      { ...third, preview_state: 'ready', preview_file_id: 'pic' },
      fourth,
    ]);

    const tiles = [...page().querySelectorAll('app-tile-grid app-model-tile')];

    const checkbox = (tile: Element) =>
      tile.querySelector<HTMLInputElement>('input[type="checkbox"]')!;

    checkbox(tiles[0]).click();
    harness.detectChanges();

    tiles[1]
      .querySelector<HTMLElement>('[data-tile-tick]')!
      .dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, shiftKey: true }));
    harness.detectChanges();

    expect(tiles.map((tile) => checkbox(tile).checked)).toEqual([true, true, false, false]);
  });

  it('keeps all tiles the same size without a picture', async () => {
    const { page, list, contents } = await open('/');

    await contents(4);
    await list(many(4));

    expect(names(page())).toHaveLength(4);
    expect(page().querySelector('app-tile-grid .col-span-2')).toBeNull();
  });

  it('announces one model after loading', async () => {
    const { page, list, contents, harness } = await open('/');

    await contents(1);
    await vi.waitFor(() => {
      harness.detectChanges();
      expect(page().querySelector('app-library-skeleton')).not.toBeNull();
    });
    await list([model()]);

    await vi.waitFor(() => {
      harness.detectChanges();
      expect(page().querySelector('app-load-state > [role="status"]')?.textContent?.trim()).toBe(
        'Loaded, 1 model',
      );
    });
  });

  it('asks for what the address says, also after "Show 24 more"', async () => {
    const { list } = await open('/?material=PETG&shown=48&proven=1');

    const request = await list([model()]);

    expect(request.params.get('limit')).toBe('48');
    expect(request.params.get('materials')).toBe('PETG');
    expect(request.params.getAll('fits')).toEqual(['fits']);
  });

  it('asks only for favourites on the Favourites page', async () => {
    const { list } = await open('/favourites');

    const request = await list([]);

    expect(request.params.get('favourites_only')).toBe('true');
  });

  it('offers ways to start only when there is no model, not even an archived one', async () => {
    const { page, list, contents } = await open('/');

    await list([]);
    await contents(0, 0);

    expect(page().querySelector('app-first-use')).not.toBeNull();
  });

  it('keeps an empty grid with a way to the archive when everything is archived', async () => {
    const { page, list, contents } = await open('/');

    await list([]);
    await contents(0, 2);

    await vi.waitFor(() => expect(page().querySelector('app-no-models-here')).not.toBeNull());
    expect(page().querySelector('app-first-use')).toBeNull();
  });

  it('takes the words of the search field into the address and back', async () => {
    const { router, list } = await open('/');
    const search = TestBed.inject(ShellSearch);

    await list([model()]);
    search.setText('sleeve');
    search.submit();

    await vi.waitFor(() => expect(router.url).toBe('/?q=sleeve'));

    await router.navigateByUrl('/');

    await vi.waitFor(() => expect(search.text()).toBe(''));
  });

  it('ticks a tile instead of opening it while something is selected', async () => {
    const { page, list, router, harness } = await open('/');

    await list([model()]);
    const tickBox = () => page().querySelector<HTMLInputElement>('input[type=checkbox]')!;

    await vi.waitFor(() => expect(tickBox()).not.toBeNull());
    tickBox().click();
    harness.detectChanges();
    page().querySelector<HTMLElement>('[data-tile-tick]')!.click();
    harness.detectChanges();

    expect(router.url).toBe('/');
    expect(tickBox().checked).toBe(false);
  });

  it('says that a collection is gone', async () => {
    const { page, contents } = await open('/collections/deleted');

    await contents(3);

    await vi.waitFor(() => expect(page().querySelector('app-list-gone')).not.toBeNull());
  });

  it('keeps the order and the focus after Back from a model, also when it reads again', async () => {
    const scrolled = vi.spyOn(window, 'scrollTo').mockImplementation(() => undefined);
    const { page, list, click, router } = await open('/');

    await list([model({ id: 'a', name: 'Adapter' }), model({ id: 'b', name: 'Bracket' })]);
    await vi.waitFor(() => expect(names(page())).toEqual(['Adapter', 'Bracket']));
    click('[data-model-link="b"]');
    await vi.waitFor(() => expect(router.url).toBe('/models/b'));

    // Longer than a minute later, so the list is read again, now with the opened model first.
    const later = Date.now() + 2 * REFRESH_AFTER_MS;
    vi.spyOn(Date, 'now').mockReturnValue(later);
    TestBed.inject(Location).back();
    await list([model({ id: 'b', name: 'Bracket 2' }), model({ id: 'a', name: 'Adapter' })]);

    await vi.waitFor(() => expect(names(page())).toEqual(['Adapter', 'Bracket 2']));
    expect(document.activeElement?.getAttribute('data-model-link')).toBe('b');
    expect(scrolled).toHaveBeenCalled();
  });

  it('adds below on "Show 24 more", also after the opened model moved to the front', async () => {
    vi.spyOn(window, 'scrollTo').mockImplementation(() => undefined);
    const { page, list, click, router, harness } = await open('/');
    const all = many(30);

    await list(all.slice(0, 24), 30);
    await vi.waitFor(() => expect(names(page()).length).toBe(24));
    click('[data-model-link="m5"]');
    await vi.waitFor(() => expect(router.url).toBe('/models/m5'));
    TestBed.inject(Location).back();
    await vi.waitFor(() => expect(names(page()).length).toBe(24));
    showMore(page()).click();
    harness.detectChanges();
    await list([all[5], ...all.filter((one) => one.id !== 'm5')], 30);

    await vi.waitFor(() => expect(names(page())).toEqual(all.map((one) => one.name)));
  });

  it('leaves newly loaded pictures below the first page of tiles', async () => {
    const { page, list, contents, harness } = await open('/');
    const first = many(24);
    const pictured = model({ id: 'later', preview_state: 'ready', preview_file_id: 'pic' });

    await contents(25);
    await list(first, 25);
    showMore(page()).click();
    harness.detectChanges();
    await list([...first, pictured], 25);

    expect(names(page()).at(-1)).toBe(pictured.name);
    expect(page().querySelector('app-tile-grid .col-span-2')).toBeNull();
  });

  it('takes the order of the server on a fresh visit', async () => {
    const { page, list, router } = await open('/');
    const adapter = model({ id: 'a', name: 'Adapter' });
    const bracket = model({ id: 'b', name: 'Bracket' });

    await list([adapter, bracket]);
    await router.navigateByUrl('/models/b');
    await router.navigateByUrl('/');
    await list([bracket, adapter]);

    await vi.waitFor(() => expect(names(page())).toEqual(['Bracket', 'Adapter']));
  });

  it('undoes a sort with Back, though the browser remembers it', async () => {
    const { list, address, router } = await open('/');

    await list([model()]);
    await address().sortBy('name');
    expect((await list([model()])).params.get('sort')).toBe('name');

    TestBed.inject(Location).back();

    expect((await list([model()])).params.get('sort')).toBe('recent');
    expect(router.url).toBe('/?was=recent');
  });

  it('remembers the order without its reversal', async () => {
    const { list, address, router } = await open('/');

    await list([model()]);
    await address().sortBy('name', true);
    await list([model()]);
    expect(router.url).toBe('/?sort=-name');
    await router.navigateByUrl('/');

    const request = await list([model()]);

    expect([request.params.get('sort'), request.params.get('reverse')]).toEqual(['name', 'false']);
  });

  it('can sort search results by last opened', async () => {
    const { list, address } = await open('/?q=comb');

    await list([model()]);
    await address().sortBy('recent');

    expect((await list([model()])).params.get('sort')).toBe('recent');
  });

  it('keeps the sort of an open saved search to itself', async () => {
    const { list, answer, address, router } = await open('/searches/s1');
    const saved = {
      id: 's1',
      name: 'PETG',
      filters: savedFilters(),
      models: 1,
      version: 1,
      lost_filters: [],
    };

    await answer('/api/v1/library/saved-searches', [saved]);
    await list([model()]);
    await address().sortBy('name');
    await list([model()]);
    await router.navigateByUrl('/');

    expect((await list([model()])).params.get('sort')).toBe('recent');
  });

  it('never shows the rows of another list, neither while loading nor when it fails', async () => {
    const { page, list, fail, router } = await open('/');

    await list([model()]);
    await vi.waitFor(() => expect(names(page())).toEqual(['Cable comb']));
    await router.navigateByUrl('/favourites');

    await vi.waitFor(() => expect(names(page())).toEqual([]));
    await fail('/api/v1/catalogue/models', 500);

    await vi.waitFor(() => expect(page().querySelector('app-problem-block')).not.toBeNull());
    expect(names(page())).toEqual([]);
  });

  it('tries again after one failed request, behind the copy on this device', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { page, fail, list } = await open('/', keptLibrary());

    await fail('/api/v1/catalogue/models', 0);
    await vi.waitFor(() => expect(names(page())).toEqual(['Cable comb', 'Headphone hook']));
    await vi.advanceTimersByTimeAsync(RETRY_MS);
    await list([model({ id: 'new', name: 'Newer' })]);

    await vi.waitFor(() => expect(names(page())).toEqual(['Newer']));
  });

  it('shows the kept library while offline, filters it and comes back', async () => {
    const { page, fail, list, address, harness } = await open('/', keptLibrary());
    const connection = TestBed.inject(Connection);

    await fail('/api/v1/catalogue/models', 0);
    connection.missed();
    connection.missed();
    await vi.waitFor(() => expect(names(page())).toEqual(['Cable comb', 'Headphone hook']));
    await address().set({ fav: true });
    harness.detectChanges();

    await vi.waitFor(() => expect(names(page())).toEqual(['Cable comb']));

    connection.answered(true);
    await list([model({ name: 'Hook from the server' })]);

    await vi.waitFor(() => expect(names(page())).toEqual(['Hook from the server']));
  });

  /** A copy with one model that the last answer of "Fits" said fits, and one that it didn't see. */
  const keptFits = (): StoredLibrary => ({
    ...keptLibrary(),
    facts: {
      fits: {
        'free:false': {
          at: 0,
          models: {
            comb: {
              at: 0,
              verdict: {
                model_id: 'comb',
                state: 'fits',
                plates_total: 1,
                distinct_plates: 1,
                plates_fitting: 1,
                left_out_optional: [],
                other_spool_has_enough: false,
                colour_change_waste_missing: false,
              },
            },
          },
        },
      },
    },
  });

  const inSection = (page: HTMLElement, section: string) =>
    [...page.querySelectorAll(`[data-section="${section}"] [data-model-link]`)].map((link) =>
      link.textContent?.trim(),
    );

  it('answers "Fits" offline from what was kept, and asks again when the server is back', async () => {
    const { page, fail, answer, list } = await open('/?fits=free', keptFits());
    const connection = TestBed.inject(Connection);

    await fail('/api/v1/catalogue/models', 0);
    connection.missed();
    connection.missed();

    await vi.waitFor(() => expect(inSection(page(), 'fits')).toEqual(['Cable comb']));
    expect(inSection(page(), 'cannot-judge')).toEqual(['Headphone hook']);
    expect(page().textContent).toContain('It may have changed since.');

    connection.answered(true);
    await list([]);
    await answer('/api/v1/catalogue/fits', { fits: [], cannot_judge: [], does_not_fit: [] });

    await vi.waitFor(() => expect(page().textContent).not.toContain('It may have changed'));
  });

  it('claims nothing offline without a kept answer, and takes only that filter off', async () => {
    const { page, fail, router } = await open('/?fits=all&fav=1', keptFits());

    await fail('/api/v1/catalogue/models', 0);
    await vi.waitFor(() => expect(page().querySelector('app-problem-block')).not.toBeNull());
    expect(names(page())).toEqual([]);
    expect(page().textContent).not.toContain('models fit');

    const remove = [...page().querySelectorAll('button')].find(
      (button) => button.textContent?.trim() === 'Remove filter',
    )!;

    remove.click();

    await vi.waitFor(() => expect(router.url).toBe('/?fav=1'));
  });

  it('keeps a filter added offline when "Fits" answers after the list', async () => {
    const { page, fail, answer, list, contents, address, router, harness } = await open(
      '/?fits=free',
      keptFits(),
    );
    const error = vi.spyOn(TestBed.inject(Toasts), 'error');
    const connection = TestBed.inject(Connection);
    const empty = { fits: [], cannot_judge: [], does_not_fit: [] };

    await list([model()]);
    await contents(2);
    await answer('/api/v1/catalogue/fits', empty);
    connection.missed();
    connection.missed();
    await address().set({ fav: true });
    harness.detectChanges();
    await fail('/api/v1/catalogue/fits', 0);
    await fail('/api/v1/catalogue/models', 0);
    connection.answered(true);
    harness.detectChanges();
    await list([model({ favourite: true })]);
    await vi.waitFor(() => expect(page().querySelector('app-fits-sections')).not.toBeNull());
    await answer('/api/v1/catalogue/fits', empty);

    expect(router.url).toContain('fav=1');
    expect(error).not.toHaveBeenCalled();
  });

  it('says that nothing matches when a kept answer has nothing left', async () => {
    const { page, fail } = await open('/?fits=free&q=nothing', keptFits());

    await fail('/api/v1/catalogue/models', 0);

    await vi.waitFor(() => expect(page().querySelector('app-filter-no-match')).not.toBeNull());
  });

  it('gives no number offline while nothing is kept on this device', async () => {
    const { page, fail } = await open('/?fits=free');

    await fail('/api/v1/catalogue/models', 0);
    await vi.waitFor(() => expect(page().querySelector('app-problem-block')).not.toBeNull());

    expect(TestBed.inject(LibraryStore).total()).toBeNull();
  });

  it('leads to all models from a saved search that the device doesn’t know', async () => {
    const { page, fail } = await open('/searches/s1', keptLibrary());

    await fail('/api/v1/library/saved-searches', 0);
    const connection = TestBed.inject(Connection);

    connection.missed();
    connection.missed();

    await vi.waitFor(() =>
      expect(page().querySelector('app-problem-block a[href="/"]')).not.toBeNull(),
    );
  });

  it('keeps one-tap shortcuts above an empty library with stock', async () => {
    const { answer, page, list, contents } = await open('/');

    await list([]);
    await contents(0, 0);
    await answer('/api/v1/filament/weigh/next', { spool: { id: 'black-a' } });
    const start = page().querySelector('app-library-start')!;
    const shortcuts = [...start.querySelectorAll('a, button')].map((one) =>
      one.textContent?.trim(),
    );

    expect(shortcuts).toEqual([
      'Log a print',
      'Weigh',
      'Add files',
      'Save a link',
      'Watch a folder',
      'More',
    ]);
    expect(start.querySelector('a[href="/add"]')?.textContent?.trim()).toBe('More');
    expect(start.compareDocumentPosition(page().querySelector('app-first-use')!)).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    );
  });

  it.each(['/?q=clip', '/?tag=brackets', '/favourites'])(
    'bypasses the start section and its reads at %s',
    async (url) => {
      const { page, http } = await open(url);

      expect(page().querySelector('app-library-start')).toBeNull();
      http.expectNone('/api/v1/printer/page');
      http.expectNone('/api/v1/planner/queue/forecast');
    },
  );

  /** The address after a step, once the page asks for its list. */
  const back = () => TestBed.inject(Location).back();

  it('puts the best match first again after a search, Back and another search', async () => {
    const { list, address, router } = await open('/');

    await list([model()]);
    await address().set({ q: 'comb' });
    await list([model()]);
    back();
    await list([model()]);
    expect(router.url).toBe('/');
    await address().set({ q: 'hook' });

    expect((await list([model()])).params.get('sort')).toBe('relevance');
  });

  it('puts the best match first on a search after Back from a sort', async () => {
    const { list, address } = await open('/');

    await list([model()]);
    await address().sortBy('name');
    await list([model()]);
    back();
    await list([model()]);
    await address().set({ q: 'hook' });

    expect((await list([model()])).params.get('sort')).toBe('relevance');
  });

  it('takes the remembered order when the words go, also after a filter step and Back', async () => {
    const { list, address } = await open('/?q=comb');

    await list([model()]);
    await address().set({ fav: true });
    await list([model()]);
    back();
    await list([model()]);
    await address().set({ q: '' });

    expect((await list([model()])).params.get('sort')).toBe('recent');
  });

  it('ignores "Best match" in an address without search words', async () => {
    const { list } = await open('/?sort=relevance');

    expect((await list([model()])).params.get('sort')).toBe('recent');
  });

  it('keeps the order an entry showed while only filters change', async () => {
    const { list, address, router } = await open('/?was=name');

    expect((await list([model()])).params.get('sort')).toBe('name');
    await address().set({ fav: true });

    expect((await list([model()])).params.get('sort')).toBe('name');
    expect(router.url).toContain('was=name');

    await address().set({ q: 'hook' });
    await list([model()]);

    expect(router.url).not.toContain('was=');
  });

  it('drops the held order once an order is chosen', async () => {
    const { list, address, router } = await open('/?was=name');

    await list([model()]);
    await address().sortBy('added');
    await list([model()]);

    expect(router.url).toBe('/?sort=added');
  });

  it('says that a search on a new page didn’t load, and offers to try again', async () => {
    const { page, list, fail, router } = await open('/?q=sleeve');

    await list([model()]);
    await router.navigateByUrl('/models/b');
    await router.navigateByUrl('/?q=petg');
    await fail('/api/v1/catalogue/models', 500);

    await vi.waitFor(() => expect(page().textContent).toContain('Try again'));
    expect(page().textContent).not.toContain('Searching for');
  });

  it('says a failed search once: on the page, not also in a message', async () => {
    const { page, list, fail, router } = await open('/?q=sleeve');
    const error = vi.spyOn(TestBed.inject(Toasts), 'error');

    await list([model()]);
    await router.navigateByUrl('/models/b');
    await router.navigateByUrl('/?q=petg');
    await fail('/api/v1/catalogue/models', 500);
    await vi.waitFor(() => expect(page().textContent).toContain('Try again'));

    expect(error).not.toHaveBeenCalled();
  });

  const petg = () => ({
    id: 's1',
    name: 'PETG',
    filters: savedFilters(),
    lost_filters: [],
    models: 1,
    version: 1,
  });

  it('drops the tiles of All models while the saved searches load', async () => {
    const { page, list, router, harness } = await open('/');

    await list([model()]);
    await vi.waitFor(() => expect(names(page())).toEqual(['Cable comb']));
    await router.navigateByUrl('/searches/s1');
    harness.detectChanges();
    await harness.fixture.whenStable();

    expect(page().querySelector('h1')).not.toBeNull();
    expect(names(page())).toEqual([]);
  });

  it('tries the saved searches again when they fail, coming from All models', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { page, list, fail, answer, router } = await open('/');

    await fail('/api/v1/library/saved-searches', 500);
    await list([model()]);
    await router.navigateByUrl('/searches/s1');
    await fail('/api/v1/library/saved-searches', 500);

    await vi.waitFor(() => expect(page().querySelector('app-problem-block')).not.toBeNull());
    expect(names(page())).toEqual([]);

    await vi.advanceTimersByTimeAsync(RETRY_MS);
    await answer('/api/v1/library/saved-searches', [petg()]);
    await list([model({ name: 'PETG clip' })]);

    await vi.waitFor(() => expect(names(page())).toEqual(['PETG clip']));
  });

  it('tries the saved searches again when a saved search is opened directly', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { page, fail, answer, list } = await open('/searches/s1');

    await fail('/api/v1/library/saved-searches', 500);
    await vi.waitFor(() => expect(page().querySelector('app-problem-block')).not.toBeNull());
    await vi.advanceTimersByTimeAsync(RETRY_MS);
    await answer('/api/v1/library/saved-searches', [petg()]);
    await list([model()]);

    await vi.waitFor(() => expect(names(page())).toEqual(['Cable comb']));
  });
});
