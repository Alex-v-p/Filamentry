/** A button that takes itself off the page hands the focus on, never to the page body. */
import { openFilteredPage, removeOverlays } from './filtered-page-testing';

describe('a button that removes itself', () => {
  afterEach(() => {
    localStorage.clear();
    removeOverlays();
  });

  it.each(['Remove', 'Clear all filters'])('moves the focus after "%s"', async (words) => {
    const page = await openFilteredPage('/?proven=1');

    await page.contents();
    await page.list([]);
    // What taking the filter off would bring.
    await page.answer('/api/v1/catalogue/models', {
      items: [{ name: 'Cable comb' }],
      total: 1,
      limit: 1,
      offset: 0,
      search: null,
    });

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

    await vi.waitFor(() => {
      page.harness.detectChanges();

      expect(button.isConnected).toBe(false);
      expect(document.activeElement).not.toBe(document.body);
    });
  });
});
