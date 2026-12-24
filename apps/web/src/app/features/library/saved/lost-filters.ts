/** The note of a saved search whose tag or collection was deleted since (board G52.9). */
import { Component, computed, inject } from '@angular/core';

import { Connection } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import { Icon } from '../../../shared/ui/icon/icon';
import { LibraryAddress } from '../data/library-address';
import { SaveSearch } from './save-search';

/** How the sentence names what was deleted, per filter of the saved search. */
const KIND_WORDS: Record<string, string> = {
  tag_ids: 'tag',
  collection_ids: 'collection',
};

@Component({
  selector: 'app-lost-filters',
  imports: [Button, Icon],
  host: { class: 'block' },
  template: `
    @if (lost().length > 0) {
      <div class="note warn mb-5">
        <app-icon name="warn" />

        <div class="col g8">
          <!-- ASSUMPTION(lost-tag): D1 words the note for a collection; a tag gets the same. -->
          @for (one of lost(); track one.id) {
            <p>
              This search used the {{ one.kind }} “{{ one.name }}”, which you deleted. It now looks
              in all models.
            </p>
          }

          <div class="row g12">
            <button
              appButton
              small
              [saving]="isSaving()"
              [unavailable]="connection.isOffline()"
              reasonId="lost-filter-reason"
              (click)="save()"
            >
              Save without it
            </button>

            @if (connection.isOffline()) {
              <span class="s m" id="lost-filter-reason">Needs a connection</span>
            }
          </div>
        </div>
      </div>
    }
  `,
})
export class LostFilters {
  protected readonly connection = inject(Connection);

  private readonly address = inject(LibraryAddress);

  private readonly saveSearch = inject(SaveSearch);

  protected readonly lost = computed(() =>
    (this.address.savedSearch()?.lost_filters ?? []).map((one) => ({
      id: one.id,
      name: one.name,
      kind: KIND_WORDS[one.filter],
    })),
  );

  protected readonly isSaving = computed(() => {
    const search = this.address.savedSearch();

    return !!search && this.saveSearch.isSaving(search.id);
  });

  protected save(): void {
    const search = this.address.savedSearch();

    if (search) {
      this.saveSearch.saveWithoutLost(search);
    }
  }
}
