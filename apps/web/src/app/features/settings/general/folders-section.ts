import { Component, inject } from '@angular/core';
import { RouterLink } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { formatTime } from '../../../core/format/instant';
import { LoadContent, LoadState, Status } from '../../../shared/ui/feedback';
import { Icon } from '../../../shared/ui/icon/icon';
import { SectionTitle } from '../section-title';
import { Folder, isWatched } from './summaries';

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
      [resource]="folder"
      failedTitle="Your folders didn’t load"
      safeText="Your files are safe."
      what="Loading your folders"
    >
      <ng-template appLoadContent let-watched>
        @if (isWatched(watched)) {
          <div class="panel row g12 px-5 py-3">
            <app-icon name="folder" />

            <div class="grow">
              <p class="b">{{ watched.name }}</p>

              <p class="s m">{{ detailOf(watched) }}</p>
            </div>

            @if (watched.state === 'available') {
              <app-status kind="ok" icon="check" words="Watching" />
            } @else if (watched.state === 'unavailable') {
              <app-status kind="warn" icon="nolink" words="Offline" />
            }
          </div>

          <a class="btn mt-3 self-start" routerLink="/folders">Manage folders</a>
        } @else {
          <p class="b">No watched folder</p>

          <p class="s m">Filamentry can pick up new files from a folder by itself.</p>

          <a class="btn sm mt-2.5 self-start" routerLink="/folders">Watch a folder</a>
        }
      </ng-template>
    </app-load-state>
  `,
})
export class FoldersSection {
  private readonly api = inject(ApiClient);

  protected readonly isWatched = isWatched;

  protected readonly folder = createResource({
    params: () => 'settings-folder',
    load: () => this.api.get('/api/v1/imports/watched'),
  });

  protected detailOf(folder: Folder): string {
    if (folder.state === 'unavailable') {
      const since = formatTime(folder.state_since);

      return since ? `Offline since ${since}. Nothing was removed.` : 'Nothing was removed.';
    }

    const checked = formatTime(folder.last_successful_scan_at);

    return checked ? `Checked at ${checked}` : 'Not checked yet';
  }
}
