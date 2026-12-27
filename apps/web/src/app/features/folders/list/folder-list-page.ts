/** Watched folders (B14, B50). The server puts those out of reach first. */
import { Component, computed, inject } from '@angular/core';
import { RouterLink } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { LoadContent, LoadSkeleton, LoadState, Status } from '../../../shared/ui/feedback';
import { FolderQuestions } from '../data/folder-questions';
import type { Folder } from '../data/folder-types';
import { INTERVAL_WORDS, checkedWords, folderStatus } from '../data/folder-words';
import { keepFresh } from '../data/refresh';

@Component({
  selector: 'app-folder-list-page',
  imports: [FolderQuestions, LoadContent, LoadSkeleton, LoadState, RouterLink, Status],
  host: { class: 'col g16' },
  template: `
    <div class="row wrap sp g12">
      <h1 class="t1" data-page-title>Watched folders</h1>

      <a class="btn pri" routerLink="/folders/new">Watch a folder</a>
    </div>

    <app-load-state
      [resource]="folders"
      variant="part"
      failedTitle="Your folders didn’t load"
      safeText="Nothing was changed."
      what="Loading watched folders"
    >
      <ng-template appLoadSkeleton>
        <p class="s m">Loading</p>
      </ng-template>

      <ng-template appLoadContent>
        @if (rows().length === 0) {
          <p class="s">
            No folder is watched yet. Filamentry can look through a folder of your model files and
            add what you choose. It only reads there, and never changes a file.
          </p>
        }

        <ul class="col g12">
          @for (row of rows(); track row.folder.id) {
            <li class="panel col g12 p-5">
              <div class="row wrap sp g12">
                <span class="col min-w-48 grow [overflow-wrap:anywhere]">
                  <a class="link b" [routerLink]="['/folders', row.folder.id]">
                    {{ row.folder.name }}
                  </a>

                  <span class="s m">{{ row.folder.path }}</span>
                </span>

                <app-status
                  [kind]="row.status.kind"
                  [icon]="row.status.icon"
                  [words]="row.status.word"
                />

                @if (row.folder.first_look) {
                  @if (row.folder.first_look !== 'done') {
                    <a class="btn sm" [routerLink]="['/folders', row.folder.id, 'first-look']">
                      Review
                    </a>
                  }
                }
              </div>

              <p class="s m">{{ row.facts }}</p>

              <app-folder-questions [folder]="row.folder" (changed)="folders.reload()" />
            </li>
          }
        </ul>
      </ng-template>
    </app-load-state>
  `,
})
export class FolderListPage {
  private readonly api = inject(ApiClient);

  protected readonly folders = createResource<string, Folder[]>({
    params: () => 'folders',
    load: () => this.api.get('/api/v1/imports/folders'),
  });

  protected readonly rows = computed(() =>
    (this.folders.data() ?? []).map((folder) => ({
      folder,
      status: folderStatus(folder.state),
      facts: [
        `${folder.models} models`,
        folder.new_files > 0 ? `${folder.new_files} new` : null,
        folder.missing_files > 0 ? `${folder.missing_files} missing` : null,
        INTERVAL_WORDS[folder.interval],
        checkedWords(folder),
      ]
        .filter(Boolean)
        .join(', '),
    })),
  );

  constructor() {
    keepFresh(
      computed(() => this.rows().some((row) => row.folder.state === 'checking')),
      () => this.folders.reload(),
    );
  }
}
