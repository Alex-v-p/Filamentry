/** A button that takes itself off the page hands the focus on, never to the page body. */
import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { Provider } from '@angular/core';

import { model } from '../data/library-testing';
import { onPhone, openFilteredPage, removeOverlays } from './filtered-page-testing';

const MODELS = '/api/v1/catalogue/models';

type Page = Awaited<ReturnType<typeof openFilteredPage>>;

describe('a button that removes itself', () => {
  let shellTitle: HTMLElement | undefined;

  afterEach(() => {
    localStorage.clear();
    removeOverlays();
    shellTitle?.remove();
    shellTitle = undefined;
  });

  /** On a phone the title of the page stands in the shell's top bar, outside the library. */
  function addShellTitle(): void {
    shellTitle = document.createElement('h1');
    shellTitle.dataset['pageTitle'] = '';
    document.body.prepend(shellTitle);
  }

  /** Every question that is open for the list, or for what taking one filter off would bring. */
  function answerModels(page: Page, about: 'list' | 'removals', found: number): number {
    const requests = TestBed.inject(HttpTestingController).match(
      ({ url, params }) => url === MODELS && (params.get('limit') === '1') === (about !== 'list'),
    );
    const open = requests.filter((request) => !request.cancelled);
    const items = Array.from({ length: found }, (_, index) => model({ id: `m${index}` }));

    open.forEach((request) =>
      request.flush({ items, total: found, limit: 24, offset: 0, search: null }),
    );
    page.harness.detectChanges();

    return open.length;
  }

  async function answered(page: Page, about: 'list' | 'removals', found: number): Promise<void> {
    await vi.waitFor(() => {
      page.harness.detectChanges();

      expect(answerModels(page, about, found)).toBeGreaterThan(0);
    });
  }

  async function press(page: Page, words: string): Promise<void> {
    const button = await vi.waitFor(() => {
      page.harness.detectChanges();

      const found = [...page.harness.routeNativeElement!.querySelectorAll('button')].find(
        (one) => one.textContent?.trim() === words,
      );

      expect(found).toBeDefined();

      return found!;
    });

    document.body.append(page.harness.fixture.nativeElement);
    button.focus();
    button.click();
  }

  /** The new list takes the whole block of the button away, a while after the button went. */
  async function expectFocusAfterNewList(page: Page, block: string, selector: string) {
    const focusIsThere = () => {
      page.harness.detectChanges();

      expect(document.activeElement?.closest(selector)).toBeTruthy();
    };

    await vi.waitFor(focusIsThere);
    await answered(page, 'list', 1);
    await vi.waitFor(() => {
      page.harness.detectChanges();

      expect(page.harness.routeNativeElement!.querySelector(block)).toBeNull();
    });

    focusIsThere();
  }

  it.each([
    ['/?proven=1', 'Remove', '[data-page-title]'],
    ['/?colour=Red&proven=1', 'Remove', '[data-filter]'],
    ['/?colour=Red&proven=1', 'Clear all filters', '[data-page-title]'],
  ])('on %s keeps the focus after "%s"', async (url, words, selector) => {
    const page = await openFilteredPage(url);

    await page.contents();
    await answered(page, 'list', 0);
    await answered(page, 'removals', 1);
    await press(page, words);

    await expectFocusAfterNewList(page, 'app-filter-no-match', selector);
  });

  const phone: Provider[] = [onPhone];

  it.each([
    ['Remove “Black”', '[data-filter]'],
    ['Remove all filters', '[data-page-title]'],
  ])('keeps the focus on a phone where nothing matches, after "%s"', async (words, selector) => {
    addShellTitle();

    const page = await openFilteredPage('/?q=bracket&colour=Black&proven=1', phone);

    await answered(page, 'list', 0);
    await page.answer('/api/v1/library/near-misses', {
      without_filters: [
        { filter: 'colours', value: null, models: 1 },
        { filter: 'proven', value: null, models: 1 },
      ],
      without_any_filter: 1,
      suggested_tags: [],
      archived: [],
    });
    await page.answer('/api/v1/library/choices', {
      colours: [{ value: 'Black', label: 'Black', count: 0 }],
    });
    await press(page, words);

    await expectFocusAfterNewList(page, 'app-nothing-found', selector);
  });
});
