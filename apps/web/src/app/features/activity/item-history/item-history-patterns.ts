/** The history drawer with one of your own things: `/patterns/item-history?kind=spool&id=…`. */
import { Component, inject, input } from '@angular/core';

import { Surfaces } from '../../../shared/ui/surface';
import { openItemHistory } from './item-history';

@Component({
  selector: 'app-item-history-patterns',
  host: { class: 'page col g16 items-start' },
  template: `
    <h1 class="t1">History of one item</h1>

    <p class="m">Add <code>?kind=spool&amp;id=…</code> to the address, then open it.</p>

    <button type="button" class="btn" [attr.aria-disabled]="!id() || null" (click)="open($event)">
      History
    </button>
  `,
})
export class ItemHistoryPatterns {
  /** From the address. */
  readonly kind = input<string>();

  readonly id = input<string>();

  private readonly surfaces = inject(Surfaces);

  protected open(event: Event): void {
    const id = this.id();

    if (id) {
      openItemHistory(this.surfaces, event.currentTarget as HTMLElement, {
        kind: this.kind() ?? 'spool',
        id,
      });
    }
  }
}
