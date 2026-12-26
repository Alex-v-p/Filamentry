/** Every filter in use with its cross, then "Clear all" (boards G34 and G39). */
import { Component, inject, input } from '@angular/core';

import { Viewport } from '../../../core/shell/viewport';
import { Icon } from '../../../shared/ui/icon/icon';
import { FilterChip } from '../../../shared/ui/lists';
import { MovesFocusOn } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { LibraryAddress } from '../data/library-address';
import { NARROWING_NAMES } from '../data/library-filters';
import { AppliedFilter, AppliedId } from './applied-filters';
import { OpenFilters } from './open-filters';

@Component({
  selector: 'app-filters-in-use',
  imports: [FilterChip, Icon, MovesFocusOn],
  host: { class: 'contents' },
  // `data-row`: when a chip goes, the focus moves to the next one.
  template: `
    @for (filter of applied(); track filter.id) {
      @if (filter.isYesNo) {
        <button
          type="button"
          class="chip flex-none"
          data-row
          appMovesFocusOn
          [attr.data-filter]="filter.id"
          [attr.aria-label]="'Remove filter: ' + filter.name"
          (click)="remove(filter)"
        >
          {{ filter.name }}

          <app-icon name="x" [size]="15" />
        </button>
      } @else {
        <app-filter-chip
          class="flex-none"
          data-row
          appMovesFocusOn
          [attr.data-filter]="filter.id"
          [label]="filter.name"
          [values]="filter.values"
          (open)="open(filter.id, $event)"
          (remove)="remove(filter)"
        />
      }
    }

    @if (applied().length > 0) {
      <button
        type="button"
        class="btn sm quiet flex-none"
        appMovesFocusOn="[data-page-title]"
        (click)="clearAll()"
      >
        Clear all
      </button>
    }
  `,
})
export class FiltersInUse {
  readonly applied = input.required<readonly AppliedFilter[]>();

  protected readonly viewport = inject(Viewport);

  private readonly address = inject(LibraryAddress);

  private readonly openFilters = inject(OpenFilters);

  private readonly toasts = inject(Toasts);

  protected open(id: AppliedId, origin: HTMLElement): void {
    if (id !== 'proven' && id !== 'fav') {
      this.openFilters.one(this.address, id, origin);
    }
  }

  protected remove(filter: AppliedFilter): void {
    void this.address.set(filter.cleared);
  }

  /** At once, and Undo puts every one of them back. */
  protected clearAll(): void {
    const filters = this.address.filters();
    const before = Object.fromEntries(NARROWING_NAMES.map((name) => [name, filters[name]]));

    void this.address.clearFilters();
    this.toasts.success('Filters cleared', {
      action: { label: 'Undo', run: () => void this.address.set(before) },
    });
  }
}
