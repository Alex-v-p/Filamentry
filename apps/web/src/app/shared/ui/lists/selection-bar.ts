import { DOCUMENT } from '@angular/common';
import { Component, computed, inject, input, output } from '@angular/core';

import { Icon } from '../icon/icon';
import { phoneViewport } from './phone-viewport';
import { Selection } from './selection';

// A surface that is open takes Escape itself; only then it clears the selection.
const OPEN_SURFACE = '.cdk-overlay-pane, [aria-modal="true"]';

/**
 * Takes the place of the filters while selecting, and keeps their height. On a phone it sits
 * above the tabs and offers "Actions"; on desktop the action buttons are projected.
 */
@Component({
  selector: 'app-selection-bar',
  imports: [Icon],
  templateUrl: './selection-bar.html',
  host: { class: 'block', '(document:keydown.escape)': 'escape($event)' },
})
export class SelectionBar {
  readonly selection = input.required<Selection>();

  /** `"Selected models"` */
  readonly label = input.required<string>();

  /** `auto` follows the window width. */
  readonly form = input<'auto' | 'desktop' | 'phone'>('auto');

  /** On a phone: fixed above the tabs. */
  readonly docked = input(true);

  /** The phone's "Actions" button: the caller opens a sheet. */
  readonly actions = output<HTMLElement>();

  private readonly document = inject(DOCUMENT);

  private readonly isNarrow = phoneViewport();

  protected readonly isPhone = computed(() =>
    this.form() === 'auto' ? this.isNarrow() : this.form() === 'phone',
  );

  protected escape(event: Event): void {
    const isTaken = event.defaultPrevented || this.document.querySelector(OPEN_SURFACE) !== null;

    if (this.selection().selecting() && !isTaken) {
      this.selection().end();
    }
  }
}
