/** The first look at a folder (B13, B90, B91). Choices are saved at once; leaving never asks. */
import { Component, computed, inject, input, signal } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { firstValueFrom } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { ApiProblem } from '../../../core/api/problem';
import { createResource } from '../../../core/data/resource';
import {
  LoadContent,
  LoadSkeleton,
  LoadState,
  Note,
  ProgressBar,
} from '../../../shared/ui/feedback';
import { SearchField } from '../../../shared/ui/forms';
import { Surfaces } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import type { FirstLook, Group, GroupChoice, GroupStanding } from '../data/folder-types';
import { STANDING_WORDS } from '../data/folder-words';
import { FolderChanges } from '../data/folders-api';
import { keepFresh } from '../data/refresh';
import { GroupDialog, GroupDialogData } from './group-dialog';

const STEP = 50;

/** The server gives at most this many groups at once. */
const MOST = 200;

const CHIPS: readonly (GroupStanding | 'all')[] = ['all', 'needs_you', 'ready', 'left_out'];

@Component({
  selector: 'app-first-look-page',
  imports: [LoadContent, LoadSkeleton, LoadState, Note, ProgressBar, RouterLink, SearchField],
  templateUrl: './first-look-page.html',
  host: { class: 'col g16' },
})
export class FirstLookPage {
  /** From the address. */
  readonly folderId = input.required<string>();

  private readonly api = inject(ApiClient);

  private readonly changes = inject(FolderChanges);

  private readonly router = inject(Router);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  protected readonly chips = CHIPS;

  protected readonly standingWords = STANDING_WORDS;

  protected readonly standing = signal<GroupStanding | 'all'>('all');

  protected readonly text = signal('');

  protected readonly shown = signal(STEP);

  protected readonly opened = signal<ReadonlySet<string>>(new Set());

  protected readonly isAdding = signal(false);

  protected readonly look = createResource<Record<string, unknown>, FirstLook>({
    params: () => ({
      folderId: this.folderId(),
      standing: this.standing() === 'all' ? undefined : this.standing(),
      text: this.text() || undefined,
      limit: this.shown(),
    }),
    load: ({ folderId, ...query }) =>
      this.api.get('/api/v1/imports/folders/{folder_id}/first-look', {
        path: { folder_id: folderId as string },
        query,
      }),
    keepPrevious: true,
  });

  protected readonly groups = computed(() => this.look.data()?.groups.items ?? []);

  constructor() {
    keepFresh(
      computed(() => {
        const state = this.look.data()?.state;

        return state === 'reading' || state === 'adding';
      }),
      () => this.look.reload(),
    );
  }

  protected filter(standing: GroupStanding | 'all'): void {
    this.standing.set(standing);
    this.shown.set(STEP);
  }

  protected search(text: string): void {
    this.text.set(text);
    this.shown.set(STEP);
  }

  protected more(): void {
    this.shown.update((now) => Math.min(now + STEP, MOST));
  }

  protected toggleFiles(key: string): void {
    const next = new Set(this.opened());

    if (!next.delete(key)) {
      next.add(key);
    }

    this.opened.set(next);
  }

  protected tick(group: Group): void {
    void this.choose({ groups: [{ key: group.key, is_ticked: !group.is_ticked }] });
  }

  protected bringBack(group: Group): void {
    void this.choose({ groups: [{ key: group.key, is_ticked: true }] });
  }

  protected setCollection(event: Event): void {
    const collection = (event.target as HTMLInputElement).value.trim();

    void this.choose({ collection: collection || null });
  }

  protected async edit(group: Group, origin: HTMLElement): Promise<void> {
    const data: GroupDialogData = {
      group,
      others: this.groups()
        .filter((one) => one.key !== group.key && one.standing !== 'already_here')
        .map(({ key, name }) => ({ key, name })),
    };
    const dialog = this.surfaces.open<GroupDialog, GroupDialogData, GroupChoice>(GroupDialog, {
      kind: 'dialog',
      title: 'What are these files?',
      data,
      origin,
      width: 560,
      ignoreOutsideClick: true,
    });
    const choice = await dialog.closed;

    if (choice) {
      await this.choose({ groups: [choice] });
    }
  }

  protected async cancel(): Promise<void> {
    const done = await this.changes.run('The folder is still being read.', (key) =>
      this.api.delete('/api/v1/imports/folders/{folder_id}/first-look', {
        path: { folder_id: this.folderId() },
        idempotencyKey: key,
      }),
    );

    if (done) {
      await this.router.navigateByUrl('/folders');
    }
  }

  /** "Add 9 models", or "Not now" with no groups. Regular checks start with either. */
  protected async add(isNotNow: boolean): Promise<void> {
    const look = this.look.data();

    if (!look || this.isAdding()) {
      return;
    }

    this.isAdding.set(true);

    let groups: string[] = [];

    if (!isNotNow) {
      try {
        groups = [...(await this.tickedKeys('ready')), ...(await this.tickedKeys('unsure'))];
      } catch (error) {
        this.toasts.error(`Nothing was added. ${ApiProblem.from(error).detail}`);
        this.isAdding.set(false);
        return;
      }
    }

    const done = await this.changes.run('Nothing was added.', (key) =>
      this.api.post('/api/v1/imports/folders/{folder_id}/first-look/add', {
        path: { folder_id: this.folderId() },
        body: { version: look.version, groups },
        idempotencyKey: key,
      }),
    );

    this.isAdding.set(false);

    if (!done) {
      this.look.reload();
      return;
    }

    await this.router.navigateByUrl(isNotNow ? '/folders' : '/');
    this.toasts.success(
      isNotNow
        ? 'The folder is watched. Its files wait in All imports.'
        : `Adding ${look.ready_to_add} ${look.ready_to_add === 1 ? 'model' : 'models'}`,
    );
  }

  private async tickedKeys(standing: GroupStanding): Promise<string[]> {
    const keys: string[] = [];
    let offset = 0;
    let total = 0;

    do {
      const look = await firstValueFrom(
        this.api.get('/api/v1/imports/folders/{folder_id}/first-look', {
          path: { folder_id: this.folderId() },
          query: { standing, limit: MOST, offset },
        }),
      );

      total = look.groups.total;
      offset += MOST;
      keys.push(...look.groups.items.filter((group) => group.is_ticked).map((group) => group.key));
    } while (offset < total);

    return keys;
  }

  private async choose(choices: {
    collection?: string | null;
    groups?: GroupChoice[];
  }): Promise<void> {
    const look = this.look.data();

    if (!look) {
      return;
    }

    await this.changes.run('Your choice isn’t saved.', (key) =>
      this.api.patch('/api/v1/imports/folders/{folder_id}/first-look', {
        path: { folder_id: this.folderId() },
        body: { version: look.version, groups: [], ...choices },
        idempotencyKey: key,
      }),
    );
    this.look.reload();
  }
}
