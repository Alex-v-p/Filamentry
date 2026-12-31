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
import { onPhone, openFilteredPage } from './filtered-page-testing';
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

  it('keeps question words when clearing the other filters removes the question line', async () => {
    const id = '46d4a591-1767-496d-a8d2-798157ab519d';
    const { harness, answer, list, button, address } = await open(
      `/?material=PETG&q=brackets&question=${id}`,
    );
    await answer(`/api/v1/ai/questions/${id}`, {
      run_id: id,
      question: 'small brackets',
      sample: true,
      filters: {
        filters: [
          { name: 'material', values: ['PETG'] },
          { name: 'q', values: ['brackets'] },
        ],
        taken_for: [],
        unused_words: [],
      },
    });
    const request = await list([model()]);
    expect(request.params.get('text')).toBe('brackets');
    expect(request.params.getAll('materials')).toEqual(['PETG']);

    expect(address()).toContain(`question=${id}`);
    expect(harness.routeNativeElement?.textContent).toContain('small brackets');

    (await button('Clear all')).click();

    await vi.waitFor(() => {
      harness.detectChanges();
      expect(address()).not.toContain('question=');
      expect(address()).toContain('q=brackets');
      expect(harness.routeNativeElement?.textContent).not.toContain('small brackets');
    });
  });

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

  it('turns "Proven fit" on as the only fit result', async () => {
    const { list, button, address } = await open('/?fit=not_checked');

    await list([model()]);
    (await button('Proven fit')).click();

    await vi.waitFor(() => expect(address()).toContain('proven=1'));
    expect(address()).not.toContain('fit=');
  });

  it('shows "Proven fit" as on when "A revision fits" is picked', async () => {
    const { list, button, address } = await open('/?fit=fits');

    await list([model()]);

    const chip = await button('Proven fit');

    expect(chip.getAttribute('aria-pressed')).toBe('true');
    chip.click();

    await vi.waitFor(() => expect(address()).toBe('/'));
  });

  it('applies the sheet’s picks and sort as one step, also without numbers', async () => {
    const page = await openFilteredPage('/', [onPhone]);

    const press = async (words: string) => {
      const found = await vi.waitFor(() => {
        page.harness.detectChanges();

        const button = [...document.querySelectorAll('button')].find((one) =>
          one.textContent?.replace(/\s+/g, ' ').trim().startsWith(words),
        );

        expect(button).toBeDefined();

        return button!;
      });

      found.click();
      page.harness.detectChanges();
    };

    const pick = (words: string) =>
      vi.waitFor(() => {
        page.harness.detectChanges();

        const label = [...document.querySelectorAll('label')].find((one) =>
          one.textContent?.includes(words),
        );

        expect(label).toBeDefined();

        const input = label!.querySelector('input')!;

        expect(input.disabled).toBe(false);
        input.click();
      });

    await page.list([model()]);
    await press('Filters');
    await page.fail('/api/v1/catalogue/choices');

    // The numbers failed, the choices stay usable.
    await press('Estimate');
    await pick('Entered by you');
    await press('Sort by');
    await pick('Name');
    await press('Show models');

    await vi.waitFor(() => expect(page.address()).toContain('sort=name'));
    expect(page.address()).toContain('estimate=');

    TestBed.inject(Location).back();

    await vi.waitFor(() => expect(page.address()).not.toContain('estimate='));
    expect(page.address()).not.toContain('sort=name');
  });

  it('reopens a folded invalid filter and focuses the exact field in one tap', async () => {
    const page = await openFilteredPage('/', [onPhone]);
    const press = async (label: string) => {
      const button = await vi.waitFor(() => {
        page.harness.detectChanges();
        const scope = document.querySelector('app-filter-panel') ?? document;
        const found = [...scope.querySelectorAll('button')].find((item) =>
          item.textContent?.trim().startsWith(label),
        );
        expect(found).toBeDefined();
        return found!;
      });
      button.click();
      page.harness.detectChanges();
    };

    await page.list([model()]);
    await press('Filters');
    await press('Size');
    const minimum = [...document.querySelectorAll<HTMLLabelElement>('app-filter-panel label')]
      .find((label) => label.textContent?.trim().startsWith('At least'))!
      .querySelector('input')!;
    minimum.value = 'oops';
    minimum.dispatchEvent(new Event('input'));
    await press('Size');
    await press('Show');

    await vi.waitFor(() => expect(document.activeElement).toBe(minimum));
    expect(minimum.getAttribute('aria-invalid')).toBe('true');
    expect(document.querySelector('app-filter-panel app-submit-summary')?.textContent).toContain(
      'Enter a size',
    );
    expect(page.address()).toBe('/');
  });

  it('opens the Save this search form in one tap when a search has no matches', async () => {
    const { list, button } = await open('/?q=spare+clip');
    await list([]);

    (await button('Save this search')).click();

    await vi.waitFor(() =>
      expect(document.querySelector('app-name-dialog')?.textContent).toContain(
        'Saves the words, filters and sort order.',
      ),
    );
  });

  it('keeps a ticked choice in view in a long list', async () => {
    const tags = Array.from({ length: 11 }, (_, place) => ({
      value: `tag-${place}`,
      label: `Tag ${place}`,
      count: 1,
    }));
    const { answer, list, button } = await open('/?tag=tag-9');

    await list([model()]);
    (await button('More filters, 1')).click();
    await answer('/api/v1/catalogue/choices', {
      ...choices,
      library: { ...choices.library, tags },
    });
    (await button('Tags Tag 9')).click();

    await vi.waitFor(() => {
      const ticked = document.querySelector<HTMLInputElement>('app-filter-group input:checked');

      expect(ticked?.closest('label')?.textContent).toContain('Tag 9');
    });
  });

  it('marks automatically applied AI tags in the filter choices', async () => {
    const { answer, list, button } = await open('/?tag=bracket');
    await list([model()]);
    (await button('More filters, 1')).click();
    await answer('/api/v1/catalogue/choices', {
      ...choices,
      library: {
        ...choices.library,
        tags: [
          { value: 'bracket', label: 'Bracket', count: 1, automatic_origin: 'ai' },
          { value: 'clip', label: 'Clip', count: 1 },
        ],
      },
    });
    (await button('Tags Bracket')).click();

    await vi.waitFor(() => {
      const labels = [...document.querySelectorAll('app-filter-group label')];
      expect(labels.find((label) => label.textContent?.includes('Bracket'))?.textContent).toContain(
        'Added by AI',
      );
      const clip = labels.find((label) => label.textContent?.includes('Clip'));
      expect(clip).toBeDefined();
      expect(clip?.textContent).not.toContain('Added by AI');
    });
  });

  it('counts "Any time" with the server’s total, and not at all once a choice is on', async () => {
    const page = await openFilteredPage('/?printed=7');
    const counted = { ...choices, total: 9 };

    const anyTime = () =>
      [...document.querySelectorAll('app-filter-group label')]
        .find((label) => label.textContent?.includes('Any time'))
        ?.textContent?.replace(/\s+/g, ' ')
        .trim();

    await page.list([model()]);

    const chip = await vi.waitFor(() => {
      const found =
        page.harness.routeNativeElement!.querySelector<HTMLButtonElement>('app-filter-chip button');

      expect(found).not.toBeNull();

      return found!;
    });

    chip.click();
    await page.answer('/api/v1/catalogue/choices', counted);
    await vi.waitFor(() => expect(anyTime()).toBe('Any time'));

    document.querySelector<HTMLInputElement>('app-filter-group input')!.click();
    await page.answer('/api/v1/catalogue/choices', counted);
    await vi.waitFor(() => expect(anyTime()).toBe('Any time9'));
  });
});
