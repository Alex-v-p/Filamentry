import { DOCUMENT } from '@angular/common';
import {
  Component,
  ElementRef,
  computed,
  effect,
  inject,
  input,
  output,
  untracked,
  viewChild,
} from '@angular/core';

import { Icon } from '../icon/icon';
import { BackStep } from './back-step';
import { phoneViewport } from './phone-viewport';
import { Selection } from './selection';

// A surface that is open takes Escape itself; only then it clears the selection.
const OPEN_SURFACE = '.cdk-overlay-pane, [aria-modal="true"]';

// Toasts lie above the surfaces and stay around; they only take Escape while they have focus.
const TOAST_LAYER = '[data-above-surfaces]';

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

  private readonly region = viewChild.required<ElementRef<HTMLElement>>('region');

  private readonly backStep = inject(BackStep);

  private readonly isNarrow = phoneViewport();

  protected readonly isPhone = computed(() =>
    this.form() === 'auto' ? this.isNarrow() : this.form() === 'phone',
  );

  constructor() {
    // On a phone, Back ends selecting before it leaves the page. An undocked bar is a picture of
    // the bar inside a page, and stays out of the history.
    effect((onCleanup) => {
      if (!this.isPhone() || !this.docked() || !this.selection().selecting()) {
        return;
      }

      const release = untracked(() => this.backStep.hold(() => this.selection().end()));

      onCleanup(release);
    });
  }

  /** For whoever opened selecting with a control that is now gone. */
  focus(): void {
    this.region().nativeElement.focus();
  }

  protected escape(event: Event): void {
    if (this.selection().selecting() && !event.defaultPrevented && !this.isEscapeTaken()) {
      this.selection().end();
    }
  }

  private isEscapeTaken(): boolean {
    if (this.document.activeElement?.closest(TOAST_LAYER)) {
      return true;
    }

    const surfaces = [...this.document.querySelectorAll(OPEN_SURFACE)];

    return surfaces.some((surface) => !surface.closest(TOAST_LAYER));
  }
}
