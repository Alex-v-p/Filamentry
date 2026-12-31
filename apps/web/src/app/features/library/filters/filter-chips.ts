/**
 * The row of chips above the grid: the four filters used most and "More filters" on a computer;
 * "Filters", "Collections", "Favourites" and the two yes/no chips on a phone.
 */
import { Component, computed, inject, input } from '@angular/core';
import { Router, RouterLink } from '@angular/router';

import { Viewport } from '../../../core/shell/viewport';
import { Chip } from '../../../shared/ui/button/chip';
import { Icon } from '../../../shared/ui/icon/icon';
import { filterSummary } from '../../../shared/ui/lists';
import { LibraryAddress } from '../data/library-address';
import { libraryLinks } from '../data/library-links';
import { AppliedFilter, CHIP_FILTERS } from './applied-filters';
import { OpenFilters } from './open-filters';
import { isProven } from './proven';

@Component({
  selector: 'app-filter-chips',
  imports: [Chip, Icon, RouterLink],
  templateUrl: './filter-chips.html',
  host: { class: 'block min-w-0' },
})
export class FilterChips {
  readonly applied = input.required<readonly AppliedFilter[]>();

  protected readonly address = inject(LibraryAddress);

  protected readonly viewport = inject(Viewport);

  private readonly openFilters = inject(OpenFilters);

  private readonly router = inject(Router);

  protected readonly links = libraryLinks;

  protected readonly isFits = computed(() => !!this.address.filters().fits);

  protected readonly isProven = computed(() => isProven(this.address.filters()));

  protected readonly isFavourites = computed(
    () => this.address.filters().fav || this.address.place().kind === 'favourites',
  );

  protected readonly material = computed(() => this.chipOf('material', 'Material'));

  protected readonly size = computed(() => this.chipOf('size', 'Size'));

  /** On a computer only what has no chip of its own. */
  protected readonly moreCount = computed(() => {
    const isPhone = this.viewport.isPhone();

    return this.applied().filter((filter) => isPhone || !CHIP_FILTERS.includes(filter.id)).length;
  });

  /** The first click turns it on; after that it opens its choice. */
  protected toggleFits(event: Event): void {
    if (this.isFits()) {
      this.openFilters.one(this.address, 'fits', event.currentTarget as HTMLElement);
    } else {
      void this.address.set({ fits: 'free' });
    }
  }

  protected toggleProven(): void {
    const isOn = this.isProven();
    const others = this.address.filters().fit.filter((one) => one !== 'fits');

    // Turned on, it is the only fit result that is asked for.
    void this.address.set({ proven: !isOn, fit: isOn ? others : [] });
  }

  protected toggleFavourites(): void {
    if (this.address.place().kind === 'favourites') {
      void this.router.navigateByUrl(libraryLinks.allModels);
    } else {
      void this.address.set({ fav: !this.address.filters().fav });
    }
  }

  protected open(filter: 'material' | 'size', event: Event): void {
    this.openFilters.one(this.address, filter, event.currentTarget as HTMLElement);
  }

  protected openAll(event: Event): void {
    this.openFilters.all(this.address, event.currentTarget as HTMLElement);
  }

  /** `"Material: PETG"`, from three `"Material, 3"`. */
  private chipOf(id: 'material' | 'size', label: string): { text: string; on: boolean } {
    const values = this.applied().find((filter) => filter.id === id)?.values ?? [];

    if (values.length === 0) {
      return { text: label, on: false };
    }

    const summary = filterSummary(label, values);

    return { text: values.length < 3 ? `${label}: ${summary}` : summary, on: true };
  }
}
