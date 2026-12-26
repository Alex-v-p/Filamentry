/** A collection without models: board G51.10. */
import { Component, computed, inject, input } from '@angular/core';

import { Icon } from '../../../shared/ui/icon/icon';
import { libraryLinks } from '../data/library-links';
import { LibraryStore } from '../data/library-store';
import { CollectionDialogs } from './collection-dialogs';

@Component({
  selector: 'app-collection-empty',
  imports: [Icon],
  host: { class: 'col g12 items-start' },
  template: `
    @if (collection(); as collection) {
      <app-icon name="folder" [size]="26" />

      <p class="b">Nothing in {{ collection.name }} yet</p>

      <p class="s m">
        @if (links.addModel) {
          Add models you already have, or choose this collection when you add a new one.
        } @else {
          Add models you already have.
        }
      </p>

      <button type="button" class="btn sm" (click)="add($event)">
        <app-icon name="plus" />
        Add models
      </button>
    }
  `,
})
export class CollectionEmpty {
  readonly collectionId = input.required<string>();

  protected readonly links = libraryLinks;

  private readonly store = inject(LibraryStore);

  private readonly dialogs = inject(CollectionDialogs);

  protected readonly collection = computed(
    () => this.store.contents()?.collections.find((one) => one.id === this.collectionId()) ?? null,
  );

  protected add(event: Event): void {
    const collection = this.collection();

    if (collection) {
      this.dialogs.addModels(collection, event.currentTarget as HTMLElement);
    }
  }
}
