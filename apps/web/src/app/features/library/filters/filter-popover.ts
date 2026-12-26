/** One filter under its chip (boards G29 and G30); a sheet on a phone. */
import { Component, computed, inject } from '@angular/core';

import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../../shared/ui/surface';
import type { LibraryAddress } from '../data/library-address';
import { LibraryStore } from '../data/library-store';
import { filterById, FilterId } from './filter-catalogue';
import { createFilterCounts } from './filter-choices';
import { FilterDraft } from './filter-draft';
import { FilterGroup } from './filter-group';
import { modelCount } from './filter-words';
import { FitsChoice } from './fits-choice';
import { onHandSentence } from './on-hand-sentence';

export interface PopoverData {
  address: LibraryAddress;

  filter: FilterId | 'fits';
}

@Component({
  selector: 'app-filter-popover',
  imports: [FilterGroup, FitsChoice, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame titleFirst>
      @if (definition; as filter) {
        <app-filter-group [definition]="filter" [draft]="draft" [counts]="counts" />
      } @else {
        <app-fits-choice [draft]="draft" />

        @if (summary(); as text) {
          <p class="s m" role="status">{{ text }}</p>
        }
      }

      <button surfaceMain type="button" class="btn pri" (click)="apply()">
        {{ showWords() }}
      </button>

      @if (definition; as filter) {
        <button surfaceOther type="button" class="btn quiet" (click)="draft.clear(filter)">
          Clear
        </button>
      } @else {
        <button surfaceOther type="button" class="btn quiet" (click)="turnOff()">Turn off</button>
      }
    </app-surface-frame>
  `,
})
export class FilterPopover {
  private readonly surface = injectSurface<PopoverData>();

  private readonly address = this.surface.data.address;

  private readonly store = inject(LibraryStore);

  protected readonly definition =
    this.surface.data.filter === 'fits' ? null : filterById(this.surface.data.filter);

  protected readonly draft = new FilterDraft(this.address.filters());

  protected readonly counts = createFilterCounts(this.address, () => this.draft.usable());

  protected readonly showWords = computed(() => {
    // Without the server a number would be a guess.
    const total = this.store.isOffline() ? undefined : this.counts.current()?.total;

    return total === undefined ? 'Show models' : `Show ${modelCount(total)}`;
  });

  protected readonly summary = computed(() => {
    const onHand = this.counts.current()?.on_hand;

    return onHand ? onHandSentence(onHand) : null;
  });

  protected apply(): void {
    if (!this.draft.check()) {
      return;
    }

    this.surface.close();
    void this.address.set(this.draft.changes());
  }

  protected turnOff(): void {
    this.surface.close();
    void this.address.set({ fits: '', loaded: false });
  }
}
