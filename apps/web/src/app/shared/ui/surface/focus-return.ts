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
  const row = control.closest<HTMLElement>(ROW);
  const nextRows = row ? siblingsOf(row, 'nextElementSibling') : [];
  const previousRows = row ? siblingsOf(row, 'previousElementSibling') : [];
  const title = titleBefore(control);

  const focusBest = () => {
    if (control.isConnected) {
      control.focus();
      return;
    }

    for (const candidate of [...nextRows, ...previousRows]) {
      const target = candidate.isConnected ? focusTargetIn(candidate) : null;

      if (target) {
        target.focus();
        return;
      }
    }

    const heading = title?.isConnected
      ? title
      : control.ownerDocument.querySelector<HTMLElement>('main h1, h1');

    focusHeading(heading);
  };

  return {
    restore: () => {
      focusBest();

      if (control.isConnected) {
        followWhenRemoved(control, focusBest);
      }
    },
  };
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

  const isBefore = (heading: HTMLElement) =>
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
