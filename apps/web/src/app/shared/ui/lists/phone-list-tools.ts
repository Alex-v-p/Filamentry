import { Component, computed, input, output } from '@angular/core';

import { Icon } from '../icon/icon';
import { groupThousands } from '../numbers/amounts';

/** Sort and filter on a phone: two buttons, and what the filters leave. */
@Component({
  selector: 'app-phone-list-tools',
  imports: [Icon],
  host: { class: 'col g12' },
  template: `
    <div class="row g8 wrap">
      <button #sortButton type="button" class="chip" (click)="openSort.emit(sortButton)">
        {{ sortTitle() }}

        <app-icon name="down" [size]="15" />
      </button>

      <button
        #filterButton
        type="button"
        class="chip"
        [attr.aria-pressed]="filterCount() > 0"
        (click)="openFilters.emit(filterButton)"
      >
        <app-icon name="filter" [size]="15" />

        {{ filterCount() > 0 ? 'Filters, ' + filterCount() : 'Filters' }}
      </button>
    </div>

    @if (filterCount() > 0) {
      <p class="s m" role="status">
        {{ result() }}

        <button
          type="button"
          class="link min-h-11 border-0 bg-transparent p-0"
          (click)="clear.emit()"
        >
          Clear filters
        </button>
      </p>
    }
  `,
})
export class PhoneListTools {
  /** The current order: `"Last printed"`. */
  readonly sortTitle = input.required<string>();

  readonly filterCount = input(0);

  readonly found = input.required<number>();

  readonly all = input.required<number>();

  /** `"models"` */
  readonly noun = input.required<string>();

  readonly openSort = output<HTMLElement>();

  readonly openFilters = output<HTMLElement>();

  readonly clear = output<void>();

  protected readonly result = computed(() => {
    const [found, all] = [this.found(), this.all()].map((n) => groupThousands(String(n)));

    return `${found} of ${all} ${this.noun()}.`;
  });
}
