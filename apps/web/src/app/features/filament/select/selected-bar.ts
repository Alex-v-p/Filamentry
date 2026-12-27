/** What can be done with the spools that are ticked (H14, H34). */
import { Component, computed, inject, input, output } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Connection, OFFLINE_REASON_ID } from '../../../core/shell/connection';
import { MovesFocusOn, keepFocusNear } from '../../../shared/ui/surface';
import { filamentLinks } from '../data/filament-links';
import type { SpoolRow } from '../data/held-rows';
import { usedUpBlockText } from './used-up-block';

/** "Select" above the list: it is back once the bar is gone. */
const SELECT_BUTTON = '[data-select-spools]';

@Component({
  selector: 'app-selected-bar',
  imports: [MovesFocusOn, RouterLink],
  host: {
    class: 'col g8',
    '(document:keydown.escape)': 'escape($event)',
  },
  template: `
    <div
      class="panel row g8 wrap py-2.5 pr-2.5 pl-5"
      role="group"
      aria-label="Selected spools"
      tabindex="-1"
      data-selected-bar
    >
      <p class="b grow" role="status">{{ selected().length }} selected</p>

      <a
        class="btn"
        [routerLink]="selected().length ? labels().path : null"
        [queryParams]="labels().query"
        [attr.tabindex]="selected().length ? null : 0"
        [attr.aria-disabled]="!selected().length || null"
      >
        Print labels
      </a>

      <button
        type="button"
        class="btn"
        [attr.aria-disabled]="!canMark() || null"
        [attr.aria-describedby]="reasonId()"
        (click)="mark()"
      >
        Mark as used up
      </button>

      <button
        type="button"
        class="btn quiet"
        [appMovesFocusOn]="selectButton"
        (click)="cancelled.emit()"
      >
        Cancel
      </button>
    </div>

    @if (reason(); as text) {
      <p class="s m" id="used-up-reason">{{ text }}</p>
    }
  `,
})
export class SelectedBar {
  readonly selected = input.required<readonly SpoolRow[]>();

  readonly used = output<void>();

  readonly cancelled = output<void>();

  protected readonly selectButton = SELECT_BUTTON;

  private readonly connection = inject(Connection);

  protected readonly reason = computed(() =>
    this.selected().length ? usedUpBlockText(this.selected()) : 'Select something first',
  );

  protected readonly labels = computed(() =>
    filamentLinks.labels(this.selected().map((row) => row.spool.id)),
  );

  protected readonly canMark = computed(
    () => !this.connection.isOffline() && this.reason() === null,
  );

  protected readonly reasonId = computed(() => {
    if (this.connection.isOffline()) {
      return OFFLINE_REASON_ID;
    }

    return this.reason() === null ? null : 'used-up-reason';
  });

  protected mark(): void {
    if (this.canMark()) {
      this.used.emit();
    }
  }

  protected escape(event: Event): void {
    if (event.defaultPrevented || document.querySelector('.cdk-overlay-pane')) {
      return;
    }

    // The tick boxes in the rows go too, so the focus can be lost outside the bar as well.
    if (document.activeElement instanceof HTMLElement) {
      keepFocusNear(document.activeElement, SELECT_BUTTON);
    }

    this.cancelled.emit();
  }
}
