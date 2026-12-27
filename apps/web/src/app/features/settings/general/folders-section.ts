import { Component, computed, inject } from '@angular/core';
import { RouterLink } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { LoadContent, LoadState, Status } from '../../../shared/ui/feedback';
import { Icon } from '../../../shared/ui/icon/icon';
import { checkedWords, folderStatus } from '../../folders/data/folder-words';
import { SectionTitle } from '../section-title';

@Component({
  selector: 'app-folders-section',
  imports: [Icon, LoadContent, LoadState, RouterLink, SectionTitle, Status],
  host: { class: 'col g16' },
  template: `
    <div class="row sp top wrap">
      <div class="col g4 grow">
        <h2 class="t2" appSectionTitle="folders">Folders</h2>

        <p class="m">
          Filamentry looks here for new files and copies them. It never changes or deletes yours.
        </p>
      </div>
    </div>

    <app-load-state
      variant="part"
      [resource]="folders"
      failedTitle="Your folders didn’t load"
      safeText="Your files are safe."
      what="Loading your folders"
    >
      <ng-template appLoadContent>
        @if (rows().length > 0) {
          <ul class="panel">
            @for (row of rows(); track row.id) {
              <li class="row g12 border-line px-5 py-3 not-first:border-t">
                <app-icon name="folder" />

                <div class="grow [overflow-wrap:anywhere]">
                  <p class="b">{{ row.name }}</p>

                  <p class="s m">{{ row.detail }}</p>
                </div>

                <app-status
                  [kind]="row.status.kind"
                  [icon]="row.status.icon"
                  [words]="row.status.word"
                />
              </li>
            }
          </ul>

          <a class="btn mt-3 self-start" routerLink="/folders">Manage folders</a>
        } @else {
          <p class="b">No watched folder</p>

          <p class="s m">Filamentry can pick up new files from a folder by itself.</p>

          <a class="btn sm mt-2.5 self-start" routerLink="/folders/new">Watch a folder</a>
        }
      </ng-template>
    </app-load-state>
  `,
})
export class FoldersSection {
  private readonly api = inject(ApiClient);

  protected readonly folders = createResource({
    params: () => 'settings-folders',
    load: () => this.api.get('/api/v1/imports/folders'),
  });

  protected readonly rows = computed(() =>
    (this.folders.data() ?? []).map((folder) => ({
      id: folder.id,
      name: folder.name,
      detail: checkedWords(folder),
      status: folderStatus(folder.state),
    })),
  );
}
