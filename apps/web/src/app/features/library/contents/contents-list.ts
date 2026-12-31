/**
 * The list beside the grid (D1, "Contents list"): the lists, collections and saved searches with
 * their numbers, which leave out archived models.
 */
import { Component, computed, inject, signal } from '@angular/core';
import { RouterLink, RouterLinkActive } from '@angular/router';

import { Connection, OFFLINE_REASON_ID } from '../../../core/shell/connection';
import { SkeletonText, Status } from '../../../shared/ui/feedback';
import { Icon } from '../../../shared/ui/icon/icon';
import { PreferenceStore } from '../../../core/preferences/preference-store';
import { CollectionDialogs } from '../collections/collection-dialogs';
import { libraryLinks } from '../data/library-links';
import { LibraryStore } from '../data/library-store';
import type { CollectionInfo } from '../data/library-types';
import { SaveSearch } from '../saved/save-search';
import { MOST_SEARCHES, orderedByName, shownCollections } from './contents-order';

const isFlag = (stored: unknown): stored is boolean => typeof stored === 'boolean';

@Component({
  selector: 'app-contents-list',
  imports: [Icon, RouterLink, RouterLinkActive, SkeletonText, Status],
  templateUrl: './contents-list.html',
  host: { class: 'block' },
})
export class ContentsList {
  private readonly store = inject(LibraryStore);

  private readonly collectionDialogs = inject(CollectionDialogs);

  private readonly saveSearch = inject(SaveSearch);

  protected readonly connection = inject(Connection);

  protected readonly offlineReasonId = OFFLINE_REASON_ID;

  protected readonly links = libraryLinks;

  protected readonly resource = this.store.contentsList;

  protected readonly contents = this.store.contents;

  private readonly allCollectionsShown = inject(PreferenceStore).preference(
    'library.all-collections',
    false,
    isFlag,
  );

  protected readonly allSearchesShown = signal(false);

  protected readonly collections = computed(() => this.contents()?.collections ?? []);

  protected readonly shownCollections = computed(() =>
    shownCollections(this.collections(), this.allCollectionsShown.value()),
  );

  protected readonly hasHiddenCollections = computed(
    () => this.shownCollections().length < this.collections().length,
  );

  protected readonly showsAllCollections = this.allCollectionsShown.value;

  private readonly searches = computed(() => orderedByName(this.contents()?.saved_searches ?? []));

  protected readonly shownSearches = computed(() =>
    this.allSearchesShown() ? this.searches() : this.searches().slice(0, MOST_SEARCHES),
  );

  protected readonly searchCount = computed(() => this.searches().length);

  protected readonly mostSearches = MOST_SEARCHES;

  protected toggleCollections(): void {
    this.allCollectionsShown.set(!this.allCollectionsShown.value());
  }

  protected createCollection(event: Event): void {
    this.collectionDialogs.create(event.currentTarget as HTMLElement);
  }

  protected collectionMenu(collection: CollectionInfo, event: Event): void {
    this.collectionDialogs.openMenu(collection, event.currentTarget as HTMLElement);
  }

  protected searchMenu(searchId: string, event: Event): void {
    this.saveSearch.openMenu(searchId, event.currentTarget as HTMLElement);
  }
}
