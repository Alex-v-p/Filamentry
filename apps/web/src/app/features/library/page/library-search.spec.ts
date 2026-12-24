/** Search pages and saved searches: the title, a changed search and a deleted tag or collection. */
import { savedFilters } from '../data/library-testing';
import { openFilteredPage, removeOverlays } from '../filters/filtered-page-testing';
import { model } from '../data/library-testing';

const SEARCHES = '/api/v1/library/saved-searches';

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

      await vi.waitFor(() => {
        page.harness.detectChanges();

        const titles = element(page).querySelectorAll('[data-page-title]');
        const chips = element(page).querySelector('app-filter-chips')!;

        expect(titles).toHaveLength(1);
        expect(titles[0].compareDocumentPosition(chips)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
      });
    },
  );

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
