import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideLocationMocks } from '@angular/common/testing';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { ShellSearch } from '../../../core/shell/shell-search';
import { PRINTER_STATUS_SOURCE } from '../../../core/shell/shell-sources';
import { DEVICE_STORAGE } from '../data/device-storage';
import { model } from '../data/library-testing';
import { libraryRoutes } from '../library.routes';

const emptyStorage = {
  read: async () => null,
  write: async () => undefined,
  readPreview: async () => null,
  writePreview: async () => undefined,
  keepPreviews: async () => undefined,
  clear: async () => undefined,
};

describe('LibraryPage', () => {
  async function open(url: string) {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter(libraryRoutes),
        provideLocationMocks(),
        { provide: DEVICE_STORAGE, useValue: emptyStorage },
        { provide: PRINTER_STATUS_SOURCE, useValue: () => undefined },
      ],
    });

    const harness = await RouterTestingHarness.create(url);
    const http = TestBed.inject(HttpTestingController);
    const page = harness.routeNativeElement!;

    /** Waits for the request of a path and answers it. */
    const answer = async (path: string, body: object | null) => {
      const request = await vi.waitFor(() => {
        const [found] = http.match((sent) => sent.url === path);

        expect(found).toBeDefined();

        return found;
      });

      request.flush(body);
      harness.detectChanges();

      return request.request;
    };

    const contents = (all: number, archived = 0) =>
      answer('/api/v1/catalogue/contents', {
        counts: { all_models: all, archived, favourites: 0, recently_opened: 0, tags: 0 },
        collections: [],
        saved_searches: [],
      });

    const list = (items: ReturnType<typeof model>[], total = items.length) =>
      answer('/api/v1/catalogue/models', { items, total, limit: 24, offset: 0, search: null });

    return { harness, page, http, answer, contents, list, router: TestBed.inject(Router) };
  }

  const names = (page: HTMLElement) =>
    [...page.querySelectorAll('[data-model-link]')].map((link) => link.textContent?.trim());

  it('shows the models in the order of the answer', async () => {
    const { page, list, contents } = await open('/');

    await list([model({ id: 'b', name: 'Bracket' }), model({ id: 'a', name: 'Adapter' })]);
    await contents(2);

    await vi.waitFor(() => expect(names(page)).toEqual(['Bracket', 'Adapter']));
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

    expect(page.querySelector('app-first-use')).not.toBeNull();
  });

  it('keeps an empty grid with a way to the archive when everything is archived', async () => {
    const { page, list, contents } = await open('/');

    await list([]);
    await contents(0, 2);

    await vi.waitFor(() => expect(page.querySelector('app-no-models-here')).not.toBeNull());
    expect(page.querySelector('app-first-use')).toBeNull();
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
    const tickBox = () => page.querySelector<HTMLInputElement>('input[type=checkbox]')!;

    await vi.waitFor(() => expect(tickBox()).not.toBeNull());
    tickBox().click();
    harness.detectChanges();
    page.querySelector<HTMLElement>('[data-tile-tick]')!.click();
    harness.detectChanges();

    expect(router.url).toBe('/');
    expect(tickBox().checked).toBe(false);
  });

  it('says that a collection is gone', async () => {
    const { page, contents } = await open('/collections/deleted');

    await contents(3);

    await vi.waitFor(() => expect(page.querySelector('app-list-gone')).not.toBeNull());
  });
});
