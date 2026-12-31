/** What changes around the list: models from another device, and a filter that is taken off. */
import { model } from '../data/library-testing';
import { openFilteredPage, removeOverlays } from '../filters/filtered-page-testing';
import { REFRESH_AFTER_MS } from '../data/library-store';

const MODELS = '/api/v1/catalogue/models';

const comb = model({ id: 'comb', name: 'Cable comb' });

const hook = model({ id: 'hook', name: 'Headphone hook' });

const listAnswer = (items: ReturnType<typeof model>[]) => ({
  items,
  total: items.length,
  limit: 24,
  offset: 0,
  search: null,
});

describe('the library page around its list', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
    removeOverlays();
  });

  async function open(url: string) {
    const page = await openFilteredPage(url);
    const element = () => page.harness.routeNativeElement!;

    const names = () =>
      [...element().querySelectorAll('[data-model-link]')].map((link) => link.textContent?.trim());

    const settled = async (check: () => void) =>
      vi.waitFor(() => {
        page.harness.detectChanges();
        check();
      });

    const press = async (selector: string) => {
      const control = element().querySelector<HTMLElement>(selector)!;

      control.focus();
      control.click();
      page.harness.detectChanges();
    };

    const focused = () => document.activeElement as HTMLElement;

    return { ...page, element, names, settled, press, focused };
  }

  it.each(['/', '/?material=PETG', '/favourites'])(
    'keeps a model added elsewhere behind "Show them" (%s)',
    async (url) => {
      const page = await open(url);

      await page.answer(MODELS, listAnswer([comb]));
      await page.settled(() => expect(page.names()).toEqual(['Cable comb']));

      // Back on the tab a while later.
      const later = Date.now() + 2 * REFRESH_AFTER_MS;

      vi.spyOn(Date, 'now').mockReturnValue(later);
      document.dispatchEvent(new Event('visibilitychange'));
      await page.answer(MODELS, listAnswer([hook, comb]));

      const showThem = () =>
        [...page.element().querySelectorAll('button')].find(
          (button) => button.textContent?.trim() === 'Show them',
        );

      await page.settled(() => expect(showThem()).toBeDefined());
      expect(page.names()).toEqual(['Cable comb']);

      showThem()!.focus();
      showThem()!.click();

      const request = await page.answer(MODELS, listAnswer([hook, comb]));

      expect(request.params.get('sort')).toBe('added');
      await page.settled(() => expect(page.names()).toEqual(['Headphone hook', 'Cable comb']));
      expect(showThem()).toBeUndefined();
      await page.settled(() => expect(page.focused().dataset['modelLink']).toBe('hook'));
    },
  );

  it('moves the focus to a neighbour, or the title, when a filter goes', async () => {
    const page = await open('/?material=PETG&colour=Black&proven=1');
    const remove = (name: string) => `[aria-label^="Remove filter: ${name}"]`;

    await page.answer(MODELS, listAnswer([comb]));
    await page.settled(() => expect(page.element().querySelector(remove('PETG'))).not.toBeNull());

    const chips = () => [...page.element().querySelectorAll<HTMLElement>('[data-filter]')];
    const [first, second, third] = chips().map((chip) => chip.dataset['filter']);
    const cross = (id: string | undefined) => {
      const chip = chips().find((one) => one.dataset['filter'] === id)!;

      return chip.matches('button')
        ? `button[data-filter="${id}"]`
        : `[data-filter="${id}"] [aria-label^="Remove filter"]`;
    };
    const isOn = (id: string | undefined) =>
      expect(page.focused().closest('[data-filter]')?.getAttribute('data-filter')).toBe(id);

    // The next one.
    await page.press(cross(second));
    await page.settled(() => isOn(third));

    // The one before.
    await page.press(cross(third));
    await page.settled(() => isOn(first));

    // None left.
    await page.press(cross(first));
    await page.settled(() => expect(page.focused().matches('[data-page-title]')).toBe(true));
  });

  it('moves the focus to the title after "Clear all"', async () => {
    const page = await open('/?material=PETG&colour=Black');

    await page.answer(MODELS, listAnswer([comb]));

    const clearAll = () =>
      [...page.element().querySelectorAll('button')].find(
        (button) => button.textContent?.trim() === 'Clear all',
      )!;

    await page.settled(() => expect(clearAll()).toBeDefined());
    clearAll().focus();
    clearAll().click();

    await page.settled(() => expect(page.focused().matches('[data-page-title]')).toBe(true));
  });
});
