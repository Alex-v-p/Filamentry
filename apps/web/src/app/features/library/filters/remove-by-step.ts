/**
 * For a button whose own step of the address takes it off the page, such as "Go back to saved" or
 * "Remove filter": without this the focus would fall to the page body.
 */
import { DOCUMENT } from '@angular/common';
import { EnvironmentInjector, afterNextRender, inject } from '@angular/core';

import { focusHeading, focusPage } from '../../../shared/ui/surface/focus-return';
import type { AppliedId } from './applied-filters';

/** Where the focus goes: to this filter in use, to the first one left, or to the page's title. */
type FocusNext = AppliedId | 'first-filter' | 'title';

/**
 * Takes the step, and then moves the focus on purpose. Never to a heading near the button: its
 * whole block can still go when the new list arrives. Without the filter it is the page's title.
 */
export type RemoveByStep = (step: Promise<unknown>, next?: FocusNext) => void;

/** Call in an injection context. */
export function injectRemoveByStep(): RemoveByStep {
  const document = inject(DOCUMENT);

  // Not the component's own: it can be gone before the focus has moved.
  const injector = inject(EnvironmentInjector);

  return (step, next = 'title') => {
    void step.then(() => afterNextRender(() => moveFocus(document, next), { injector }));
  };
}

function moveFocus(document: Document, next: FocusNext): void {
  const filter = next === 'title' ? null : filterInUse(document, next);
  const title = document.querySelector<HTMLElement>('[data-page-title]');

  if (filter) {
    filter.focus();
  } else if (title) {
    focusHeading(title);
  } else {
    focusPage(document);
  }
}

function filterInUse(
  document: Document,
  next: Exclude<FocusNext, 'title'>,
): HTMLElement | null | undefined {
  const selector = next === 'first-filter' ? '[data-filter]' : `[data-filter="${next}"]`;
  const chip = document.querySelector<HTMLElement>(selector);

  return chip?.matches('button') ? chip : chip?.querySelector('button');
}
