/** The heading that a new page and the skip link put the focus on. */
export function focusPageTitle(document: Document, options?: FocusOptions): void {
  const title =
    document.querySelector<HTMLElement>('[data-page-title]') ??
    document.querySelector<HTMLElement>('h1');

  if (!title) {
    return;
  }

  // A heading takes focus only by script, so it gets no place in the tab order.
  title.tabIndex = -1;
  title.focus(options);
}
