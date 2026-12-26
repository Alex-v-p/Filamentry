/** Every filter in use with its cross, then "Clear all" (boards G34 and G39). */
import { DOCUMENT } from '@angular/common';
import { Component, EnvironmentInjector, afterNextRender, inject, input } from '@angular/core';

import { Viewport } from '../../../core/shell/viewport';
import { Icon } from '../../../shared/ui/icon/icon';
import { FilterChip } from '../../../shared/ui/lists';
import { focusHeading, focusPage } from '../../../shared/ui/surface/focus-return';
import { Toasts } from '../../../shared/ui/toast';
import { LibraryAddress } from '../data/library-address';
import { NARROWING_NAMES } from '../data/library-filters';
import { AppliedFilter, AppliedId } from './applied-filters';
import { OpenFilters } from './open-filters';

@Component({
  selector: 'app-filters-in-use',
  imports: [FilterChip, Icon],
  host: { class: 'contents' },
  template: `
    @for (filter of applied(); track filter.id) {
      @if (filter.isYesNo) {
        <button
          type="button"
          class="chip flex-none"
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
          [attr.data-filter]="filter.id"
          [label]="filter.name"
          [values]="filter.values"
          (open)="open(filter.id, $event)"
          (remove)="remove(filter)"
        />
      }
    }

    @if (applied().length > 0) {
      <button type="button" class="btn sm quiet flex-none" (click)="clearAll()">Clear all</button>
    }
  `,
})
export class FiltersInUse {
  readonly applied = input.required<readonly AppliedFilter[]>();

  protected readonly viewport = inject(Viewport);

  private readonly address = inject(LibraryAddress);

  private readonly openFilters = inject(OpenFilters);

  private readonly toasts = inject(Toasts);

  private readonly document = inject(DOCUMENT);

  /** Not the component's own: with the last filter this row goes, before the focus has moved. */
  private readonly injector = inject(EnvironmentInjector);

  protected open(id: AppliedId, origin: HTMLElement): void {
    if (id !== 'proven' && id !== 'fav') {
      this.openFilters.one(this.address, id, origin);
    }
  }

  protected remove(filter: AppliedFilter): void {
    const applied = this.applied();
    const index = applied.findIndex((one) => one.id === filter.id);
    const neighbour = applied[index + 1] ?? applied[index - 1];

    void this.address.set(filter.cleared).then(() => this.focusAfterRemoval(neighbour?.id));
  }

  /** At once, and Undo puts every one of them back. */
  protected clearAll(): void {
    const filters = this.address.filters();
    const before = Object.fromEntries(NARROWING_NAMES.map((name) => [name, filters[name]]));

    void this.address.clearFilters().then(() => this.focusAfterRemoval());
    this.toasts.success('Filters cleared', {
      action: { label: 'Undo', run: () => void this.address.set(before) },
    });
  }

  /** The chip that was pressed is gone: the next one, else the one before, else the title. */
  private focusAfterRemoval(neighbour?: AppliedId): void {
    afterNextRender(
      () => {
        const chip = neighbour
          ? this.document.querySelector<HTMLElement>(`[data-filter="${neighbour}"]`)
          : null;
        const control = chip?.matches('button') ? chip : chip?.querySelector('button');
        const title = this.document.querySelector<HTMLElement>('[data-page-title]');

        if (control) {
          control.focus();
        } else if (title) {
          focusHeading(title);
        } else {
          focusPage(this.document);
        }
      },
      { injector: this.injector },
    );
  }
}
