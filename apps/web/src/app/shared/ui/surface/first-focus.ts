import { SurfaceForm, SurfaceKind } from './surface-types';

const FIELD =
  'input:not([type="hidden"]):not([disabled]), select:not([disabled]), ' +
  'textarea:not([disabled]), button[aria-haspopup="listbox"]:not([disabled])';

const BUTTON = 'button:not([disabled]), a[href]';

export function isField(element: Element): boolean {
  return element.matches(FIELD);
}

/**
 * Where the focus goes when a surface opens (docs/design/flows/D0.md). A part marked with
 * `data-surface-focus` comes first, for example the current choice of a menu.
 */
export function firstFocus(
  pane: HTMLElement,
  kind: SurfaceKind,
  form: SurfaceForm,
): HTMLElement | null {
  const find = (selector: string) => pane.querySelector<HTMLElement>(selector);
  const title = find('[data-surface-title]');

  if (form === 'sheet' && find('[data-surface-title-first]')) {
    return title;
  }

  const wanted = find('[data-surface-focus]') ?? find(FIELD);

  if (wanted) {
    return wanted;
  }

  if (kind === 'drawer') {
    return title;
  }

  if (kind === 'dialog') {
    return find('[data-surface-main] button') ?? title;
  }

  const body = find('[data-surface-content]');

  return body?.querySelector<HTMLElement>(BUTTON) ?? find('[data-surface-buttons] button') ?? title;
}
