/**
 * Filters without a result (boards G35 and G78): for each filter whose removal gives a model,
 * what removing it brings.
 */
import { Component, computed, inject } from '@angular/core';
import { Observable, forkJoin, map, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { ProblemBlock } from '../../../shared/ui/feedback';
import { LibraryAddress } from '../data/library-address';
import type { LibraryFilters } from '../data/library-filters';
import { DeviceCopy } from '../data/device-copy';
import { LibraryQuestion, catalogueQuery } from '../data/library-query';
import { offlineView } from '../data/offline-view';
import { LibraryStore } from '../data/library-store';
import { AppliedFilter, appliedFilters } from './applied-filters';
import { injectFilterNames } from './filter-names';
import { modelCount } from './filter-words';
import { removeByStep } from './remove-by-step';

/** How many models a question gives, and the first of them. */
interface Brought {
  total: number;

  first: string | undefined;
}

/** What taking one filter off brings. The filter is named later, when its words are known. */
interface Found {
  id: AppliedFilter['id'];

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
              (click)="remove(removal.filter, $event)"
            >
              Remove
            </button>
          </li>
        }
      </ul>
    }

    <div>
      <button type="button" class="btn" (click)="clearAll($event)">Clear all filters</button>
    </div>
  `,
})
export class FilterNoMatch {
  private readonly address = inject(LibraryAddress);

  private readonly store = inject(LibraryStore);

  private readonly api = inject(ApiClient);

  private readonly deviceCopy = inject(DeviceCopy);

  private readonly names = injectFilterNames(this.address);

  private readonly applied = computed(() =>
    appliedFilters(
      this.address.filters(),
      this.names(),
      this.address.namesInAddress(),
      this.address.place().kind,
    ),
  );

  private readonly found = createResource<{ filters: LibraryFilters; offline: boolean }, Found[]>({
    params: () => ({ filters: this.address.filters(), offline: this.store.isOffline() }),
    load: ({ offline }) => this.loadRemovals(offline),
  });

  protected readonly removals = computed(() => {
    const applied = this.applied();

    return (this.found.data() ?? []).flatMap(({ id, brings }) => {
      const filter = applied.find((one) => one.id === id);

      if (!filter) {
        return [];
      }

      // A chip for one tag has the tag's name as its own; "Tags" alone says nothing.
      const values = id === 'tag' ? [filter.name] : filter.values;

      return [{ filter, title: `Remove “${values.join(', ')}”`, brings }];
    });
  });

  protected remove(filter: AppliedFilter, event: Event): void {
    removeByStep(event, () => this.address.set(filter.cleared));
  }

  protected clearAll(event: Event): void {
    removeByStep(event, () => this.address.clearFilters());
  }

  private loadRemovals(isOffline: boolean) {
    const applied = this.applied();

    if (applied.length === 0) {
      return of<Found[]>([]);
    }

    const without = applied.map((filter) => {
      const filters = { ...this.address.filters(), ...filter.cleared };
      const question = { place: this.address.place(), filters, order: this.address.order() };
      const brought = isOffline ? this.onDevice(question) : this.onServer(question);

      return brought.pipe(
        map(({ total, first }): Found | null => {
          if (total === 0) {
            return null;
          }

          const name = total === 1 ? `: ${first}` : '';

          return { id: filter.id, brings: `${modelCount(total)}${name}` };
        }),
      );
    });

    return forkJoin(without).pipe(map((found) => found.filter((one) => one !== null)));
  }

  private onServer(question: LibraryQuestion): Observable<Brought> {
    const query = { ...catalogueQuery(question), limit: 1 };

    return this.api
      .get('/api/v1/catalogue/models', { query })
      .pipe(map(({ total, items }) => ({ total, first: items[0]?.name })));
  }

  /** From the models on this device; a question that they can't answer brings nothing. */
  private onDevice(question: LibraryQuestion): Observable<Brought> {
    const copy = this.deviceCopy.library();
    const models = copy ? offlineView(copy, question).models : [];

    return of({ total: models.length, first: models[0]?.name });
  }
}
