const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), ' +
  'select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

const ROW = 'tr, li, [role="row"], article, [data-row]';

const HEADING = 'h1, h2, h3, [role="heading"]';

export interface RememberedPlace {
  /**
   * Focuses the control. If it is gone: the next row, else the previous row, else the list title.
   * If the control disappears a moment later, as after deleting, the focus moves on the same way.
   */
  restore(): void;
}

/** Remembers where a control stands, so that the focus finds its way back when it is gone. */
export function rememberPlace(control: HTMLElement): RememberedPlace {
  const focusBest = bestFocusFor(control);

  return { restore: () => focusAndFollow(focusBest) };
}

/**
 * For a change that may take a control off the page. Nothing moves now; only when the control goes
 * and takes the focus with it, the focus moves on as after `restore`.
 *
 * `next` is a selector for the place that comes first then, before the next row. It is looked up
 * once the control is gone, so it can name something that the change brings.
 */
export function keepFocusNear(control: HTMLElement, next = ''): void {
  const focusBest = bestFocusFor(control, next);

  followWhenRemoved(control, () => focusAndFollow(focusBest));
}

/** Focuses the best place there is. When that goes too, the focus moves on in the same way. */
function focusAndFollow(focusBest: () => HTMLElement | null): void {
  const focused = focusBest();

  if (focused) {
    followWhenRemoved(focused, () => focusAndFollow(focusBest));
  }
}

/**
 * What to focus, worked out now, while the control still has its neighbours. The function gives
 * back what it focused.
 */
function bestFocusFor(control: HTMLElement, next = ''): () => HTMLElement | null {
  // A tile marks itself with `data-row`: the card inside it has no neighbours of its own.
  const row = control.closest<HTMLElement>('[data-row]') ?? control.closest<HTMLElement>(ROW);
  const nextRows = row ? siblingsOf(row, 'nextElementSibling') : [];
  const previousRows = row ? siblingsOf(row, 'previousElementSibling') : [];
  const title = titleBefore(control);

  return () => {
    if (control.isConnected) {
      control.focus();
      return control;
    }

    const named = next ? control.ownerDocument.querySelector<HTMLElement>(next) : null;

    if (named) {
      return focusNamed(named);
    }

    for (const candidate of [...nextRows, ...previousRows]) {
      const target = candidate.isConnected ? focusTargetIn(candidate) : null;

      if (target) {
        target.focus();
        return target;
      }
    }

    const heading = title?.isConnected ? title : pageTitle(control.ownerDocument);

    focusHeading(heading);

    return heading;
  };
}

/** The control in it, such as the button of a chip. Text, or a part with `tabindex`, itself. */
function focusNamed(named: HTMLElement): HTMLElement {
  const target = named.hasAttribute('tabindex') ? named : focusTargetIn(named);

  if (target) {
    target.focus();
    return target;
  }

  focusHeading(named);

  return named;
}

/** The page's heading, or the page itself where it has none: never the body. */
export function focusPage(document: Document): void {
  focusHeading(pageTitle(document));
}

function pageTitle(document: Document): HTMLElement | null {
  return (
    document.querySelector<HTMLElement>('[data-page-title]') ??
    document.querySelector<HTMLElement>('main h1, h1') ??
    document.querySelector<HTMLElement>('main')
  );
}

/** Headings take no focus by themselves. */
export function focusHeading(heading: HTMLElement | null | undefined): void {
  if (!heading) {
    return;
  }

  if (!heading.hasAttribute('tabindex')) {
    heading.tabIndex = -1;
  }

  heading.focus();
}

function siblingsOf(
  row: HTMLElement,
  direction: 'nextElementSibling' | 'previousElementSibling',
): HTMLElement[] {
  const rows: HTMLElement[] = [];
  let sibling = row[direction];

  while (sibling) {
    if (sibling instanceof HTMLElement && sibling.matches(ROW)) {
      rows.push(sibling);
    }

    sibling = sibling[direction];
  }

  return rows;
}

function focusTargetIn(row: HTMLElement): HTMLElement | null {
  return row.matches(FOCUSABLE) ? row : row.querySelector<HTMLElement>(FOCUSABLE);
}

/** The last heading in front of the list, or in front of the control when it is in no list. */
function titleBefore(control: HTMLElement): HTMLElement | null {
  const list = control.closest('table, ul, ol, [role="table"], [role="list"]') ?? control;
  const headings = [...control.ownerDocument.querySelectorAll<HTMLElement>(HEADING)];

  // The heading of a tile or row names one item, not the list.
  const isBefore = (heading: HTMLElement) =>
    !heading.closest(ROW) &&
    (list.compareDocumentPosition(heading) & Node.DOCUMENT_POSITION_PRECEDING) !== 0;

  return headings.filter(isBefore).at(-1) ?? null;
}

/** Watches until the focus goes elsewhere: only a focus that got lost may be moved. */
function followWhenRemoved(control: HTMLElement, moveOn: () => void): void {
  const document = control.ownerDocument;

  const stop = () => {
    observer.disconnect();
    document.removeEventListener('focusin', stopWhenElsewhere);
  };

  const stopWhenElsewhere = (event: FocusEvent) => {
    if (event.target !== control) {
      stop();
    }
  };

  const observer = new MutationObserver(() => {
    if (control.isConnected) {
      return;
    }

    stop();

    if (document.activeElement === document.body || !document.activeElement) {
      moveOn();
    }
  });

  observer.observe(document.body, { childList: true, subtree: true });
  document.addEventListener('focusin', stopWhenElsewhere);
}
