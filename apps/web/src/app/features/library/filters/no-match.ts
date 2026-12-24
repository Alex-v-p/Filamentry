/**
 * Filters without a result (boards G35 and G78): for each filter whose removal gives a model,
 * what removing it brings.
 */
import { Component, computed, inject } from '@angular/core';
import { forkJoin, map, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { ProblemBlock } from '../../../shared/ui/feedback';
import { LibraryAddress } from '../data/library-address';
import type { LibraryFilters } from '../data/library-filters';
import { catalogueQuery } from '../data/library-query';
import { LibraryStore } from '../data/library-store';
import { AppliedFilter, appliedFilters } from './applied-filters';
import { modelCount } from './filter-words';

interface Removal {
  filter: AppliedFilter;

  title: string;

  brings: string;
}

@Component({
  selector: 'app-filter-no-match',
  imports: [ProblemBlock],
  host: { class: 'col g24 max-w-[620px] pt-4' },
  template: `
    <app-problem-block
      icon="filter"
      heading="No model has all of these"
      text="Remove one filter to see more."
    />

    @if (removals().length > 0) {
      <ul class="panel px-5 max-md:px-4">
        @for (removal of removals(); track removal.filter.id) {
          <li class="row g12 sp border-line py-3.5 [&+li]:border-t">
            <span class="min-w-0">
              <span class="b">{{ removal.title }}</span>
              <br />
              <span class="s m">{{ removal.brings }}</span>
            </span>

            <button
              type="button"
              class="btn sm"
              [attr.aria-label]="removal.title"
              (click)="remove(removal.filter)"
            >
              Remove
            </button>
          </li>
        }
      </ul>
    }

    <div>
      <button type="button" class="btn" (click)="clearAll()">Clear all filters</button>
    </div>
  `,
})
export class FilterNoMatch {
  private readonly address = inject(LibraryAddress);

  private readonly store = inject(LibraryStore);

  private readonly api = inject(ApiClient);

  private readonly applied = computed(() => {
    const names = {
      tag: {},
      collection: Object.fromEntries(
        (this.store.contents()?.collections ?? []).map((one) => [one.id, one.name]),
      ),
    };

    return appliedFilters(
      this.address.filters(),
      names,
      this.address.namesInAddress(),
      this.address.place().kind,
    );
  });

  private readonly found = createResource<LibraryFilters, Removal[]>({
    params: () => this.address.filters(),
    load: () => this.loadRemovals(),
  });

  protected readonly removals = computed(() => this.found.data() ?? []);

  protected remove(filter: AppliedFilter): void {
    void this.address.set(filter.cleared);
  }

  protected clearAll(): void {
    void this.address.clearFilters();
  }

  private loadRemovals() {
    const applied = this.applied();

    if (applied.length === 0) {
      return of<Removal[]>([]);
    }

    const without = applied.map((filter) => {
      const query = catalogueQuery({
        place: this.address.place(),
        filters: { ...this.address.filters(), ...filter.cleared },
        order: this.address.order(),
      });

      return this.api.get('/api/v1/catalogue/models', { query: { ...query, limit: 1 } }).pipe(
        map((answer): Removal | null => {
          if (answer.total === 0) {
            return null;
          }

          const name = answer.total === 1 ? `: ${answer.items[0].name}` : '';
          // A tag's name is only known to the row of filters in use.
          const values = filter.id === 'tag' ? [filter.name] : filter.values;

          return {
            filter,
            title: `Remove “${values.join(', ')}”`,
            brings: `${modelCount(answer.total)}${name}`,
          };
        }),
      );
    });

    return forkJoin(without).pipe(map((removals) => removals.filter((one) => one !== null)));
  }
}
