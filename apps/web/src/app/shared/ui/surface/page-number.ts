import { Location } from '@angular/common';

/**
 * Angular's number of the page in the history, which it uses to return after a refused Back
 * (`canceledNavigationResolution: 'computed'`). The entries of surfaces copy the number of their
 * page.
 */
const PAGE_NUMBER_KEY = 'ɵrouterPageId';

/** Keeps the numbers in the browser history right when a page takes the place of a surface. */
export class PageNumber {
  /** The number of the page on the screen; null before the first page. */
  private shown: number | null = null;

  constructor(private readonly location: Location) {}

  /** At the end of a navigation. */
  remember(): void {
    this.shown = this.inBrowser();
  }

  /**
   * The new page has the entry of a surface, with the number of the page below it. With the same
   * number twice the router could not tell the two apart when Back is refused. Call after the last
   * moment that the navigation can fail and before the router reads the number, at its end.
   */
  raise(): void {
    const number = this.inBrowser();

    if (number !== null) {
      this.location.replaceState(this.location.path(true), '', {
        ...(this.location.getState() as object),
        [PAGE_NUMBER_KEY]: number + 1,
      });
    }
  }

  /** After a refused or failed Back the router is on its way back to the page on the screen. */
  isReturning(): boolean {
    return this.shown !== null && this.inBrowser() !== this.shown;
  }

  private inBrowser(): number | null {
    const state = this.location.getState() as Record<string, unknown> | null;
    const number = state?.[PAGE_NUMBER_KEY];

    return typeof number === 'number' ? number : null;
  }
}
