import { Location } from '@angular/common';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideLocationMocks } from '@angular/common/testing';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { PRINTER_STATUS_SOURCE } from '../../../core/shell/shell-sources';
import { DEVICE_STORAGE } from '../data/device-storage';
import { memoryStorage, model } from '../data/library-testing';
import { libraryRoutes } from '../library.routes';
import type { CatalogueChoices } from './filter-catalogue';

const choices: CatalogueChoices = {
  total: 7,
  estimates: [],
  on_hand: null,
  library: {
    total: 7,
    materials: [
      { value: 'PETG', label: 'PETG', count: 7 },
      { value: 'PLA', label: 'PLA', count: 0 },
    ],
    colours: [],
    tags: [],
    collections: [],
    creators: [],
    source_kinds: [],
    licence_groups: [],
    fits: [],
    printers: [],
    last_results: [],
    printed_within: [],
    sizes: [],
    part_counts: [],
  },
};

describe('the filters of the library', () => {
  afterEach(() => {
    localStorage.clear();
    document.querySelectorAll('.cdk-overlay-container').forEach((element) => element.remove());
  });

  async function open(url: string) {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter(libraryRoutes),
        provideLocationMocks(),
        { provide: DEVICE_STORAGE, useValue: memoryStorage().storage },
        { provide: PRINTER_STATUS_SOURCE, useValue: () => undefined },
      ],
    });

    const harness = await RouterTestingHarness.create(url);
    const http = TestBed.inject(HttpTestingController);

    TestBed.inject(Router).setUpLocationChangeListener();

    const answer = async (path: string, body: object) => {
      const request = await vi.waitFor(() => {
        const found = http.match((sent) => sent.url === path).filter((one) => !one.cancelled);

        expect(found.length).toBeGreaterThan(0);

        return found.at(-1)!;
      });

      request.flush(body);
      harness.detectChanges();

      return request.request;
    };

    const list = (items: ReturnType<typeof model>[], total = items.length) =>
      answer('/api/v1/catalogue/models', {
        items,
        total,
        limit: 24,
        offset: 0,
        search: null,
      });

    /** Surfaces live outside the page, so the whole document is searched. */
    const button = async (words: string) =>
      vi.waitFor(() => {
        harness.detectChanges();

        const found = [...document.querySelectorAll('button'), ...pageButtons()].find(
          (one) => one.textContent?.replace(/\s+/g, ' ').trim() === words,
        );

        expect(found).toBeDefined();

        return found!;
      });

    const pageButtons = () => [...harness.routeNativeElement!.querySelectorAll('button')];

    const address = () => TestBed.inject(Location).path();

    return { harness, answer, list, button, address };
  }

  it('applies the picks of a popover only with its button', async () => {
    const { answer, list, button, address } = await open('/');

    await list([model()]);
    (await button('Material')).click();
    await answer('/api/v1/catalogue/choices', choices);

    const [petg, pla] = await vi.waitFor(() => {
      const boxes = document.querySelectorAll<HTMLInputElement>('app-filter-group input');

      expect(boxes.length).toBe(2);

      return [...boxes];
    });

    // A choice that gives nothing can't be ticked.
    expect(pla.disabled).toBe(true);

    petg.click();

    const counted = await answer('/api/v1/catalogue/choices', choices);

    expect(counted.params.getAll('materials')).toEqual(['PETG']);
    expect(address()).not.toContain('material');

    (await button('Show 7 models')).click();

    await vi.waitFor(() => expect(address()).toContain('material=PETG'));
  });

  it('says what removing a filter brings when nothing has them all', async () => {
    const { answer, list, button, address } = await open('/?colour=Red&proven=1');

    await list([]);

    // One request per filter: the list without it, here "Proven fit" or "Red".
    const requests = await vi.waitFor(() => {
      const found = TestBed.inject(HttpTestingController).match(
        (sent) => sent.url === '/api/v1/catalogue/models',
      );

      expect(found.length).toBe(2);

      return found;
    });

    for (const request of requests) {
      const isWithoutProven = !request.request.params.has('fits');
      const items = isWithoutProven ? [model({ name: 'Hex bit tray' })] : [];

      request.flush({ items, total: items.length, limit: 1, offset: 0, search: null });
    }

    (await button('Remove')).click();

    // Only the filter whose removal gives something is offered.
    await vi.waitFor(() => expect(address()).not.toContain('proven'));
    expect(address()).toContain('colour=Red');
  });

  it('takes every filter off at once, and Undo puts them back', async () => {
    const { list, button, address } = await open('/?material=PETG&colour=Black');

    await list([model()]);
    (await button('Clear all')).click();

    await vi.waitFor(() => expect(address()).toBe('/'));

    (await button('Undo')).click();

    await vi.waitFor(() => {
      expect(address()).toContain('material=PETG');
      expect(address()).toContain('colour=Black');
    });
  });
});
