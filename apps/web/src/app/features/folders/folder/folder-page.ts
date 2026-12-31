/** One watched folder (B47, B48). There is no "Missing files" page yet: the API lists none. */
import { Component, computed, inject, input, signal } from '@angular/core';
import { Router, RouterLink } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { SaveActions } from '../../../core/saves/save-actions';
import type { components } from '../../../core/api/generated/api';
import {
  LoadContent,
  LoadSkeleton,
  LoadState,
  Note,
  ProgressBar,
  Status,
} from '../../../shared/ui/feedback';
import { Toasts } from '../../../shared/ui/toast';
import { pastMoment } from '../../library/tiles/tile-dates';
import { FolderQuestions } from '../data/folder-questions';
import type { CheckInterval, Folder, FolderFile, LeftOutFile } from '../data/folder-types';
import {
  INTERVALS,
  INTERVAL_WORDS,
  checkedWords,
  folderStatus,
  leftOutWords,
} from '../data/folder-words';
import { FolderChanges } from '../data/folders-api';
import { keepFresh } from '../data/refresh';

const FEW = 3;

const MORE = 50;

interface Lists {
  newFiles: components['schemas']['Page_FolderFileOut_'];
  known: components['schemas']['Page_FolderFileOut_'];
  leftOut: components['schemas']['Page_LeftOutOut_'];
}

@Component({
  selector: 'app-folder-page',
  imports: [
    FolderQuestions,
    LoadContent,
    LoadSkeleton,
    LoadState,
    Note,
    ProgressBar,
    RouterLink,
    Status,
  ],
  templateUrl: './folder-page.html',
  host: { class: 'col g24' },
})
export class FolderPage {
  /** From the address. */
  readonly folderId = input.required<string>();

  private readonly api = inject(ApiClient);

  private readonly changes = inject(FolderChanges);

  private readonly actions = inject(SaveActions);

  private readonly router = inject(Router);

  private readonly toasts = inject(Toasts);

  protected readonly intervals = INTERVALS;

  protected readonly intervalWords = INTERVAL_WORDS;

  protected readonly isStopping = signal(false);

  protected readonly shownNew = signal(FEW);

  protected readonly shownKnown = signal(FEW);

  protected readonly shownLeftOut = signal(FEW);

  protected readonly folder = createResource<string, Folder>({
    params: () => this.folderId(),
    load: (folderId) =>
      this.api.get('/api/v1/imports/folders/{folder_id}', { path: { folder_id: folderId } }),
  });

  protected readonly newFiles = createResource<
    { folderId: string; limit: number },
    Lists['newFiles']
  >({
    params: () => ({ folderId: this.folderId(), limit: this.shownNew() }),
    load: ({ folderId, limit }) =>
      this.api.get('/api/v1/imports/folders/{folder_id}/new-files', {
        path: { folder_id: folderId },
        query: { limit },
      }),
    keepPrevious: true,
  });

  protected readonly known = createResource<{ folderId: string; limit: number }, Lists['known']>({
    params: () => ({ folderId: this.folderId(), limit: this.shownKnown() }),
    load: ({ folderId, limit }) =>
      this.api.get('/api/v1/imports/folders/{folder_id}/known-files', {
        path: { folder_id: folderId },
        query: { limit },
      }),
    keepPrevious: true,
  });

  protected readonly leftOut = createResource<
    { folderId: string; limit: number },
    Lists['leftOut']
  >({
    params: () => ({ folderId: this.folderId(), limit: this.shownLeftOut() }),
    load: ({ folderId, limit }) =>
      this.api.get('/api/v1/imports/folders/{folder_id}/left-out', {
        path: { folder_id: folderId },
        query: { limit },
      }),
    keepPrevious: true,
  });

  protected readonly status = computed(() => {
    const folder = this.folder.data();

    return folder ? folderStatus(folder.state) : null;
  });

  protected readonly checked = computed(() => {
    const folder = this.folder.data();

    return folder ? checkedWords(folder) : '';
  });

  private readonly isChecking = computed(() => this.folder.data()?.state === 'checking');

  constructor() {
    keepFresh(this.isChecking, () => this.reload());
  }

  protected reload(): void {
    this.folder.reload();
    this.newFiles.reload();
    this.known.reload();
    this.leftOut.reload();
  }

  protected more(list: 'new' | 'known' | 'leftOut'): void {
    const shown = { new: this.shownNew, known: this.shownKnown, leftOut: this.shownLeftOut }[list];

    shown.update((now) => Math.min(now + MORE, 200));
  }

  protected words(file: LeftOutFile): string {
    return leftOutWords(file.reason);
  }

  protected when(moment: string): string {
    return pastMoment(moment, Date.now()) ?? '';
  }

  protected linkOf(file: FolderFile): { to: string[]; words: string } | null {
    if (file.import_id) {
      return { to: ['/add', file.import_id], words: 'Review' };
    }

    return file.model_id ? { to: ['/models', file.model_id], words: 'Open' } : null;
  }

  protected async check(): Promise<void> {
    await this.changes.check(this.folderId(), () => this.reload());
  }

  protected async cancelCheck(): Promise<void> {
    await this.actions.run({
      doing: 'cancelling the check',
      notDone: 'The check isn’t cancelled.',
      send: (key) =>
        this.api.post('/api/v1/imports/folders/{folder_id}/end-check', {
          path: { folder_id: this.folderId() },
          idempotencyKey: key,
        }),
      done: () => this.reload(),
      refused: () => this.reload(),
    });
  }

  protected rename(event: Event): void {
    event.preventDefault();

    const field = (event.target as HTMLFormElement).elements.namedItem('name') as HTMLInputElement;
    const name = field.value.trim();

    if (!name) {
      this.toasts.error('Give the folder a name.');
      return;
    }

    void this.change({ name });
  }

  protected setInterval(event: Event): void {
    void this.change({ interval: (event.target as HTMLSelectElement).value as CheckInterval });
  }

  protected setPaused(isPaused: boolean): void {
    void this.change({ is_paused: isPaused });
  }

  protected async stopWatching(): Promise<void> {
    const name = this.folder.data()?.name;
    const folderId = this.folderId();

    await this.actions.run({
      doing: `stopping to watch ${name}`,
      notDone: 'The folder is still watched.',
      send: (key) =>
        this.api.delete('/api/v1/imports/folders/{folder_id}', {
          path: { folder_id: folderId },
          idempotencyKey: key,
        }),
      done: () => {
        void this.router.navigateByUrl('/folders');

        return { text: `${name} is no longer watched. Its models stay.` };
      },
    });
  }

  protected async bringBack(file: LeftOutFile): Promise<void> {
    await this.actions.run({
      doing: `bringing back ${file.file_name}`,
      notDone: `${file.file_name} isn’t back.`,
      send: (key) =>
        this.api.post('/api/v1/imports/folders/{folder_id}/left-out/{left_out_id}/bring-back', {
          path: { folder_id: this.folderId(), left_out_id: file.id },
          idempotencyKey: key,
        }),
      done: () => {
        this.reload();

        return { text: `${file.file_name} is back in All imports` };
      },
      refused: () => this.reload(),
    });
  }

  private async change(changes: {
    name?: string;
    interval?: CheckInterval;
    is_paused?: boolean;
  }): Promise<void> {
    const folder = this.folder.data()!;

    await this.actions.run({
      doing: `saving the change to ${folder.name}`,
      notDone: 'The change isn’t saved.',
      send: (key) =>
        this.api.patch('/api/v1/imports/folders/{folder_id}', {
          path: { folder_id: folder.id },
          body: { version: folder.version, ...changes },
          idempotencyKey: key,
        }),
      done: () => this.reload(),
      refused: () => this.reload(),
    });
  }
}
