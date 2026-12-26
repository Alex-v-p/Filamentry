/** Collections and saved searches on a phone: board G58. */
import { Component, computed, inject } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Connection, OFFLINE_REASON_ID } from '../../../core/shell/connection';
import { PageChrome } from '../../../core/shell/page-chrome';
import { LoadContent, LoadSkeleton, LoadState } from '../../../shared/ui/feedback';
import { Icon } from '../../../shared/ui/icon/icon';
import type { IconName } from '../../../shared/ui/icon/icons';
import { orderedByName } from '../contents/contents-order';
import { libraryLinks } from '../data/library-links';
import { LibraryStore } from '../data/library-store';
import { CollectionDialogs } from './collection-dialogs';

interface Entry {
  icon: IconName;

  name: string;

  count: number | null;

  link: string;
}

interface Group {
  heading: string;

  entries: Entry[];
}

@Component({
  selector: 'app-collections-page',
  imports: [Icon, LoadContent, LoadSkeleton, LoadState, RouterLink],
  host: { class: 'col g16' },
  template: `
    <app-load-state
      [resource]="store.contentsList"
      failedTitle="Collections didn’t load"
      safeText="Your models and files are safe."
      what="Loading the collections"
    >
      <ng-template appLoadSkeleton>
        <p class="s m">Loading</p>
      </ng-template>

      <ng-template appLoadContent>
        <div class="col g16">
          @for (group of groups(); track group.heading) {
            <section class="col">
              <h2 class="s m mb-1">{{ group.heading }}</h2>

              @for (entry of group.entries; track entry.link) {
                <a class="row g12 min-h-13 border-line not-last:border-b" [routerLink]="entry.link">
                  <app-icon [name]="entry.icon" />

                  <span class="grow [overflow-wrap:anywhere]">{{ entry.name }}</span>

                  <span class="m">{{ entry.count }}</span>
                </a>
              }
            </section>
          }

          <button
            type="button"
            class="btn self-start"
            [attr.aria-disabled]="connection.isOffline() || null"
            [attr.aria-describedby]="connection.isOffline() ? offlineReasonId : null"
            [attr.title]="connection.isOffline() ? 'Needs a connection' : null"
            (click)="create($event)"
          >
            <app-icon name="plus" />
            New collection
          </button>
        </div>
      </ng-template>
    </app-load-state>
  `,
})
export class CollectionsPage {
  protected readonly store = inject(LibraryStore);

  protected readonly connection = inject(Connection);

  protected readonly offlineReasonId = OFFLINE_REASON_ID;

  private readonly dialogs = inject(CollectionDialogs);

  protected readonly groups = computed<Group[]>(() => {
    const contents = this.store.contents();

    if (!contents) {
      return [];
    }

    const collections = contents.collections.map((one) => ({
      icon: 'folder' as const,
      name: one.name,
      count: one.models,
      link: libraryLinks.collection(one.id),
    }));
    const searches = orderedByName(contents.saved_searches).map((one) => ({
      icon: 'filter' as const,
      name: one.name,
      count: one.models,
      link: libraryLinks.savedSearch(one.id),
    }));
    const more: Entry[] = [
      {
        icon: 'history',
        name: 'Recently opened',
        count: contents.counts.recently_opened,
        link: libraryLinks.recent,
      },
      { icon: 'edit', name: 'Tags and names', count: null, link: libraryLinks.tagsAndNames },
      {
        icon: 'reset',
        name: 'Archived models',
        count: contents.counts.archived,
        link: libraryLinks.archive,
      },
    ];

    return [
      { heading: 'Collections', entries: collections },
      { heading: 'Saved searches', entries: searches },
      { heading: 'More', entries: more },
    ].filter((group) => group.entries.length > 0);
  });

  constructor() {
    this.store.open();
    this.store.refreshContents();
    inject(PageChrome).describe(() => ({ title: 'Collections' }));
  }

  protected create(event: Event): void {
    if (!this.connection.isOffline()) {
      this.dialogs.create(event.currentTarget as HTMLElement);
    }
  }
}
