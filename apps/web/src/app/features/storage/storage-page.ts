import { Component, DestroyRef, computed, effect, inject, signal, untracked } from '@angular/core';
import { tap } from 'rxjs';

import { ApiClient } from '../../core/api/api-client';
import type { components } from '../../core/api/generated/api';
import { createResource } from '../../core/data/resource';
import { DemoState } from '../../core/demo/demo-state';
import { Clock } from '../../core/format/clock';
import { formatTime } from '../../core/format/instant';
import { ActionDone, SaveActions } from '../../core/saves/save-actions';
import { Connection } from '../../core/shell/connection';
import { PageChrome } from '../../core/shell/page-chrome';
import { Viewport } from '../../core/shell/viewport';
import { StorageStatus } from '../../core/status/storage-status';
import { sizeText } from '../../core/status/words';
import { Button } from '../../shared/ui/button/button';
import { LoadContent, LoadSkeleton, LoadState, Note, SkeletonRows } from '../../shared/ui/feedback';
import { Surfaces } from '../../shared/ui/surface';
import { ask } from '../settings/ask-dialog';
import { BackupSection } from './backup-section';
import { HealthSection } from './health-section';
import { Clearable, SpaceSection, Storage } from './space-section';
import { StorageNav } from './storage-nav';

/** How often the page asks again while it is visible (docs/design/D9.md, "Health"). */
const REFRESH_MS = 30_000;

type Cleared = components['schemas']['ClearedOut'];

/**
 * Storage and backup (boards F24, F32 and F40). It reads what is there and clears previews and the
 * cache. It never makes, restores or removes a backup.
 */
@Component({
  selector: 'app-storage-page',
  imports: [
    BackupSection,
    Button,
    HealthSection,
    LoadContent,
    LoadSkeleton,
    LoadState,
    Note,
    SkeletonRows,
    SpaceSection,
    StorageNav,
  ],
  templateUrl: './storage-page.html',
  host: { class: 'block' },
})
export class StoragePage {
  private readonly api = inject(ApiClient);

  private readonly saves = inject(SaveActions);

  private readonly surfaces = inject(Surfaces);

  private readonly status = inject(StorageStatus);

  private readonly connection = inject(Connection);

  private readonly demo = inject(DemoState);

  protected readonly viewport = inject(Viewport);

  protected readonly now = inject(Clock).now;

  protected readonly storage = createResource({
    params: () => 'storage',
    load: () => this.api.get('/api/v1/storage'),
  });

  protected readonly health = createResource({
    params: () => 'storage-health',
    load: () => this.api.get('/api/v1/storage/health'),
  });

  protected readonly folders = createResource({
    params: () => 'storage-folders',
    load: () => this.api.get('/api/v1/imports/folders'),
  });

  protected readonly printer = createResource({
    params: () => 'storage-printer',
    load: () => this.api.get('/api/v1/printer/demo-state'),
  });

  protected readonly ai = createResource({
    params: () => 'storage-ai',
    load: () => this.api.get('/api/v1/ai/status'),
  });

  protected readonly clearing = signal<Clearable | null>(null);

  protected readonly isChecking = signal(false);

  protected readonly isOffline = this.connection.isOffline;

  protected readonly hasDemoData = computed(() => this.demo.strip() !== null);

  constructor() {
    // The bar then offers no way to the page you are on.
    inject(PageChrome).describe(() => ({ tellsAboutDisk: true }));

    const timer = setInterval(() => {
      if (document.visibilityState !== 'hidden') {
        this.refresh();
      }
    }, REFRESH_MS);

    inject(DestroyRef).onDestroy(() => clearInterval(timer));

    effect(() => {
      if (this.connection.restored() > 0) {
        untracked(() => this.refresh());
      }
    });
  }

  /** Clearing previews asks first; clearing the cache doesn't. */
  protected async clear(what: Clearable): Promise<void> {
    if (what === 'previews' && !(await this.askToClearPreviews())) {
      return;
    }

    this.clearing.set(what);

    await this.saves.run<Cleared>({
      doing: what === 'previews' ? 'clearing previews' : 'clearing the cache',
      notDone: what === 'previews' ? 'The previews weren’t cleared.' : 'The cache wasn’t cleared.',
      send: (idempotencyKey) =>
        what === 'previews'
          ? this.api.post('/api/v1/storage/previews/clear', { idempotencyKey })
          : this.api.post('/api/v1/storage/cache/clear', { idempotencyKey }),
      done: (cleared) => {
        this.clearing.set(null);
        this.refresh();

        return { text: clearedText(what, cleared) };
      },
      refused: () => this.clearing.set(null),
    });
  }

  protected async checkNow(): Promise<void> {
    const store = this.health.setter();

    this.isChecking.set(true);

    await this.saves.run({
      doing: 'checking the system',
      notDone: 'The check didn’t run.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/storage/health/check', { idempotencyKey }).pipe(tap(store)),
      done: (health): ActionDone | undefined => {
        const foldersKnown = this.folders.data() !== undefined && !this.folders.refreshFailed();

        this.isChecking.set(false);
        this.refresh();

        // With something wrong or unknown, only the rows change.

        return health?.is_all_well && foldersKnown
          ? { text: 'Everything works. Checked just now.' }
          : undefined;
      },
      refused: () => this.isChecking.set(false),
    });
  }

  /** A request still on its way is left alone, so that a slow server can answer. */
  private refresh(): void {
    for (const resource of [this.storage, this.health, this.folders, this.printer, this.ai]) {
      if (!resource.busy()) {
        resource.reload();
      }
    }

    this.status.refresh();
  }

  private askToClearPreviews(): Promise<boolean> {
    const previews = this.storage.data()?.rows.find((row) => row.kind === 'previews');
    const size = previews?.size_bytes;
    const frees = size === null || size === undefined ? '' : `This frees ${sizeText(size)}. `;
    const room = this.storage.data()?.disk.has_room_for_previews;

    return ask(this.surfaces, {
      title: 'Clear all previews?',
      paragraphs: [
        `${frees}Your files, notes and history stay.`,
        room === false
          ? 'Pictures come back when 1 GB is free.'
          : 'Pictures come back one by one, which takes a few minutes. Until then models show ' +
            'without a picture.',
      ],
      stay: 'Keep them',
      go: 'Clear previews',
    });
  }

  protected lowSpaceHeading(disk: Storage['disk']): string | null {
    // Below 100 MB the bar says it (F40).
    if (!disk.is_low || !disk.has_room_for_files || disk.free_bytes === null) {
      return null;
    }

    return `${sizeText(disk.free_bytes)} left on the disk`;
  }

  protected filesLostHeading(disk: Storage['disk']): string {
    const since = formatTime(disk.files_lost_at);

    return since ? `Your files can’t be reached since ${since}` : 'Your files can’t be reached';
  }
}

/** Null when only a look-up says that it worked: then nothing is known about the size. */
function clearedText(what: Clearable, cleared: Cleared | null): string {
  if (!cleared) {
    return what === 'previews' ? 'Previews cleared' : 'Cache cleared';
  }

  const freed = `${sizeText(cleared.freed_bytes)} freed`;

  if (what === 'cache') {
    return freed;
  }

  return cleared.has_room_for_previews
    ? `${freed}. Previews are being made again.`
    : `${freed}. Pictures come back when 1 GB is free.`;
}
