/** What is remembered of each history step, kept for the tab so that a reload keeps it. */

const STORAGE_KEY = 'filamentry.history-places';

const MOST_STEPS = 100;

/** How to find a link or control again after its page was built anew. */
export interface FocusedItem {
  selector: string;

  /** Which of the elements that match the selector. */
  index: number;
}

export interface Place {
  scrollY: number;

  item: FocusedItem | null;
}

export class HistoryPlaces {
  private readonly places: Map<string, Place>;

  constructor(private readonly window: Window) {
    this.places = new Map(this.read());
  }

  get(step: string): Place | undefined {
    return this.places.get(step);
  }

  set(step: string, place: Place): void {
    // Inserted anew, so that the steps left out are those not visited for longest.
    this.places.delete(step);
    this.places.set(step, place);

    try {
      const newest = [...this.places].slice(-MOST_STEPS);

      this.window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(newest));
    } catch {
      // Storage is full or blocked: the places then last until a reload.
    }
  }

  private read(): [string, Place][] {
    try {
      return JSON.parse(this.window.sessionStorage.getItem(STORAGE_KEY) ?? '[]');
    } catch {
      return [];
    }
  }
}

function itemsMatching(document: Document, selector: string): HTMLElement[] {
  const content = document.querySelector('main') ?? document.body;

  return Array.from(content.querySelectorAll<HTMLElement>(selector));
}

/** The focused link or control in the page's content, if it can be told apart later. */
export function describeFocus(document: Document): FocusedItem | null {
  const focused = document.activeElement;

  if (!(focused instanceof HTMLElement)) {
    return null;
  }

  const href = focused.getAttribute('href');
  let selector: string;

  if (focused.id) {
    selector = `[id="${quoted(focused.id)}"]`;
  } else if (href !== null) {
    selector = `[href="${quoted(href)}"]`;
  } else {
    return null;
  }

  const index = itemsMatching(document, selector).indexOf(focused);

  return index < 0 ? null : { selector, index };
}

export function findItem(document: Document, item: FocusedItem): HTMLElement | null {
  return itemsMatching(document, item.selector)[item.index] ?? null;
}

/** For use inside a quoted attribute selector. */
function quoted(value: string): string {
  return value.replace(/["\\]/g, '\\$&');
}
