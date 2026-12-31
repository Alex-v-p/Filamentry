/** Search pages and saved searches: the title, a changed search and a deleted tag or collection. */
import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { SessionCache } from '../../../core/data/session-cache';
import { model, savedFilters } from '../data/library-testing';
import { onPhone, openFilteredPage, removeOverlays } from '../filters/filtered-page-testing';
import { SaveSearch } from '../saved/save-search';
import { SearchAnswer } from '../search/search-answer';

const SEARCHES = '/api/v1/library/saved-searches';

const MODELS = '/api/v1/catalogue/models';

const fitRow = (id: string) => ({
  model: {
    id,
    name: id,
    favourite: false,
    is_demo: false,
    good_prints: 0,
    has_file: true,
    needed_parts: 1,
    preview_file_id: null,
    preview_state: 'no_file',
  },
  verdict: {
    model_id: id,
    state: 'cannot_judge',
    plates_total: 1,
    distinct_plates: 1,
    plates_fitting: null,
    left_out_optional: [],
    other_spool_has_enough: false,
    colour_change_waste_missing: false,
  },
});

const gramAnswer = { matches: [], no_estimate: [], material_unknown: [] };

const fitAnswer = (cannotJudge: string[] = []) => ({
  fits: [],
  cannot_judge: cannotJudge.map(fitRow),
  does_not_fit: [],
});

const savedSearch = (changes: object = {}) => ({
  id: 's1',
  name: 'Small cables',
  version: 1,
  filters: savedFilters({ tag_ids: ['gone'], materials: ['PETG'] }),
  lost_filters: [],
  ...changes,
});

describe('search pages of the library', () => {
  afterEach(() => {
    localStorage.clear();
    removeOverlays();
  });

  type Page = Awaited<ReturnType<typeof openFilteredPage>>;

  const element = (page: Page) => page.harness.routeNativeElement!;

  const button = (page: Page, words: string) =>
    [...element(page).querySelectorAll('button')].find((one) => one.textContent?.trim() === words);

  it.each(['/?q=comb', '/?q=comb&maxg=50', '/?q=comb&fits=free'])(
    'puts one title above the chips on %s',
    async (url) => {
      const page = await openFilteredPage(url);

      await page.list([model(), model({ id: 'b' })]);

      if (url.includes('maxg')) {
        await page.answer('/api/v1/catalogue/grams', gramAnswer);
      }

      if (url.includes('fits')) {
        await page.answer('/api/v1/catalogue/fits', fitAnswer(['c']));
      }

      await vi.waitFor(() => {
        page.harness.detectChanges();

        const titles = element(page).querySelectorAll('[data-page-title]');
        const chips = element(page).querySelector('app-filter-chips')!;

        expect(titles).toHaveLength(1);
        expect(titles[0].compareDocumentPosition(chips)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
      });
    },
  );

  it('puts the title below the chips, with the sort button, on a phone', async () => {
    const page = await openFilteredPage('/?q=comb', [onPhone]);

    await page.list([model(), model({ id: 'b' })]);

    await vi.waitFor(() => {
      page.harness.detectChanges();

      const titles = element(page).querySelectorAll('[data-page-title]');
      const chips = element(page).querySelector('app-filter-chips')!;
      const sort = element(page).querySelector('app-sort-menu')!;

      expect(titles).toHaveLength(1);
      expect(chips.compareDocumentPosition(titles[0])).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
      expect(titles[0].compareDocumentPosition(sort)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    });
  });

  it('keeps the title while another filter’s answer is on its way', async () => {
    const page = await openFilteredPage('/?q=comb&fits=free');
    const title = () => element(page).querySelector('[data-page-title]')?.textContent?.trim();

    await page.list([]);
    await page.answer('/api/v1/catalogue/fits', fitAnswer(['c']));
    await vi.waitFor(() => {
      page.harness.detectChanges();
      expect(title()).toContain('1 model');
    });

    await page.router.navigateByUrl('/?q=comb&fits=free&proven=1');
    page.harness.detectChanges();

    expect(title()).toContain('1 model');

    await page.router.navigateByUrl('/?q=hook&fits=free');
    page.harness.detectChanges();

    expect(title()).toBeUndefined();
  });

  it('knows no number while the list still answers the words before', async () => {
    const page = await openFilteredPage('/?q=comb');

    await page.list([model(), model({ id: 'b' })]);

    const search = page.harness.routeDebugElement!.injector.get(SearchAnswer);

    await vi.waitFor(() => {
      page.harness.detectChanges();
      expect(search.total()).toBe(2);
    });

    // The words change first; the list is asked and answers only after that.
    await page.router.navigateByUrl('/?q=hook');
    page.harness.detectChanges();

    expect(search.isSearching()).toBe(true);
    expect(search.total()).toBeNull();

    await page.list([model()]);

    await vi.waitFor(() => {
      page.harness.detectChanges();
      expect(search.total()).toBe(1);
    });
  });

  it('counts the models that can’t be judged in the title, when none fits', async () => {
    const page = await openFilteredPage('/?q=comb&fits=free');

    await page.list([]);
    await page.answer('/api/v1/catalogue/fits', fitAnswer(['c']));

    await vi.waitFor(() => {
      page.harness.detectChanges();

      const title = element(page).querySelector('[data-page-title]');

      expect(title?.textContent).toContain('1 model');
    });
  });

  it.each([
    ['all_words', true],
    ['one', false],
  ])('offers to sort the results, except on a clear match (%s)', async (layout, hasSort) => {
    const page = await openFilteredPage('/?q=comb');

    await page.answer(MODELS, {
      items: [model(), model({ id: 'b' })],
      total: 2,
      limit: 24,
      offset: 0,
      search: { layout, corrections: [], matched_fields: ['name'] },
    });

    await vi.waitFor(() => {
      page.harness.detectChanges();

      expect(element(page).querySelector('app-sort-menu') !== null).toBe(hasSort);
    });
  });

  async function openSaved(search: object, url = '/searches/s1'): Promise<Page> {
    const page = await openFilteredPage(url);

    await page.answer(SEARCHES, [search]);
    await page.list([model()]);
    page.harness.detectChanges();

    return page;
  }

  it('offers to save a changed saved search, or to go back to it', async () => {
    const page = await openSaved(savedSearch(), '/searches/s1?changed=1&material=PLA');

    expect(button(page, 'Save this search')).toBeUndefined();
    expect(button(page, 'Save changes')).toBeDefined();

    button(page, 'Go back to saved')!.click();

    await vi.waitFor(() => expect(page.address()).toBe('/searches/s1'));
  });

  it('offers neither on an unchanged saved search', async () => {
    const page = await openSaved(savedSearch());

    expect(button(page, 'Save changes')).toBeUndefined();
    expect(button(page, 'Go back to saved')).toBeUndefined();
  });

  it('shows the newest, and tries nothing again, when it was saved elsewhere', async () => {
    const page = await openSaved(savedSearch(), '/searches/s1?changed=1&material=PLA');

    button(page, 'Save changes')!.click();

    const request = await page.sent(`${SEARCHES}/s1`);

    request.flush(
      { code: 'changed_elsewhere', detail: 'Changed.', status: 409, about_key: true },
      { status: 409, statusText: 'Conflict' },
    );

    await vi.waitFor(() => expect(page.text()).toContain('Changed on another device'));

    expect(page.text()).not.toContain('Try again');

    const show = [...document.querySelectorAll('button')].find(
      (one) => one.textContent?.trim() === 'Show newest',
    )!;

    show.click();

    await vi.waitFor(() => expect(page.address()).toBe('/searches/s1'));
  });

  const lost = savedSearch({ lost_filters: [{ filter: 'tag_ids', id: 'gone', name: 'bike' }] });

  it('runs a saved search without the tag that was deleted, and says so', async () => {
    const page = await openFilteredPage('/searches/s1');

    await page.answer(SEARCHES, [lost]);

    const request = await page.sent('/api/v1/catalogue/models');

    expect(request.request.params.getAll('tag_ids') ?? []).toEqual([]);
    expect(request.request.params.getAll('materials')).toEqual(['PETG']);

    page.harness.detectChanges();

    expect(page.text()).toContain('the tag “bike”, which you deleted');
  });

  it('shows that a save is on its way, until it is answered or the owner signs out', async () => {
    const page = await openSaved(savedSearch(), '/searches/s1?changed=1&material=PLA');
    const save = () => element(page).querySelector<HTMLButtonElement>('button[appButton]')!;

    save().click();
    page.harness.detectChanges();

    expect(save().getAttribute('aria-disabled')).toBe('true');

    // Signing out drops the save without an answer.
    TestBed.inject(SessionCache).clear();

    expect(TestBed.inject(SaveSearch).isSaving('s1')).toBe(false);
  });

  it('sends one save for a double click', async () => {
    const page = await openSaved(savedSearch(), '/searches/s1?changed=1&material=PLA');

    button(page, 'Save changes')!.click();
    button(page, 'Save changes')!.click();

    const requests = TestBed.inject(HttpTestingController).match(`${SEARCHES}/s1`);

    expect(requests).toHaveLength(1);
  });

  it.each([
    ['stays on the page that was opened meanwhile', '/?q=hook', '/?q=hook'],
    ['shows the saved search when nothing else was opened', null, '/searches/s1'],
  ])('after a save %s', async (_behaviour, elsewhere, expected) => {
    const page = await openSaved(savedSearch(), '/searches/s1?changed=1&material=PLA');

    button(page, 'Save changes')!.click();

    const request = await page.sent(`${SEARCHES}/s1`);

    if (elsewhere) {
      await page.router.navigateByUrl(elsewhere);
    }

    request.flush({ id: 's1', version: 2, event_id: null });

    await vi.waitFor(() => expect(page.address()).toBe(expected));
  });

  it('takes a deleted tag out of an address that still names it', async () => {
    const page = await openSaved(lost, '/searches/s1?changed=1&tag=gone&material=PLA');

    await vi.waitFor(() => expect(page.address()).toBe('/searches/s1?changed=1&material=PLA'));
  });

  it('doesn’t bring the deleted tag back after a filter and "Save without it"', async () => {
    const page = await openSaved(lost);

    button(page, 'Proven fit')!.click();
    await page.list([model()]);
    page.harness.detectChanges();

    expect(page.address()).not.toContain('gone');

    button(page, 'Save without it')!.click();
    await page.answer(`${SEARCHES}/s1`, { id: 's1', version: 2, event_id: null });
    await page.answer(SEARCHES, [
      savedSearch({ version: 2, filters: savedFilters({ materials: ['PETG'] }) }),
    ]);

    const request = await page.sent(MODELS);

    expect(request.request.params.getAll('tag_ids') ?? []).toEqual([]);
  });

  it('saves the search without the deleted tag, keeping what was saved otherwise', async () => {
    const page = await openSaved(lost, '/searches/s1?changed=1&material=PLA');

    button(page, 'Save without it')!.click();

    const request = await page.sent(`${SEARCHES}/s1`);

    expect(request.request.body).toEqual({
      name: 'Small cables',
      version: 1,
      filters: savedFilters({ tag_ids: [], materials: ['PETG'] }),
    });
  });
});
