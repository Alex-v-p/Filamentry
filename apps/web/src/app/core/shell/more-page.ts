import { Component, computed, effect, inject } from '@angular/core';
import { Router, RouterLink } from '@angular/router';

import { Icon } from '../../shared/ui/icon/icon';
import { ApiClient } from '../api/api-client';
import { createResource } from '../data/resource';
import { DemoState } from '../demo/demo-state';
import { Clock } from '../format/clock';
import {
  aiStatusLine,
  lastBackupLine,
  offlineFoldersLine,
  storageProblemLine,
} from '../status/short-lines';
import { StorageStatus } from '../status/storage-status';
import { BUILT_PAGES } from './built-pages';
import { jobLine } from './job-line';
import { KeyboardShortcuts } from './keyboard-shortcuts';
import { MENU_ENTRIES, ShellMenuEntry } from './menu-entries';
import { ARCHIVED_COUNT, BACKGROUND_JOBS } from './shell-sources';
import { SignOut } from './sign-out';
import { Viewport } from './viewport';

/** The phone's More tab: the items of the header menu, as a page (board F27). */
@Component({
  selector: 'app-more-page',
  imports: [Icon, RouterLink],
  templateUrl: './more-page.html',
  host: { class: 'flex flex-col gap-6' },
})
export class MorePage {
  private readonly api = inject(ApiClient);

  private readonly jobs = inject(BACKGROUND_JOBS);

  private readonly clock = inject(Clock);

  private readonly disk = inject(StorageStatus).disk;

  private readonly demo = inject(DemoState);

  protected readonly shortcuts = inject(KeyboardShortcuts);

  protected readonly signingOut = inject(SignOut);

  protected readonly archived = inject(ARCHIVED_COUNT).count;

  protected readonly entries = MENU_ENTRIES;

  protected readonly job = computed(() => jobLine(this.jobs.running()));

  private readonly storage = createResource({
    params: () => 'more-storage',
    load: () => this.api.get('/api/v1/storage'),
  });

  private readonly health = createResource({
    params: () => 'more-health',
    load: () => this.api.get('/api/v1/storage/health'),
  });

  private readonly ai = createResource({
    params: () => (BUILT_PAGES.ai ? 'more-ai' : undefined),
    load: () => this.api.get('/api/v1/ai/status'),
  });

  /** "Filamentry 0.1.0, with demo data"; empty until the version is known. */
  protected readonly version = computed(() => {
    const version = this.health.data()?.version;

    if (!version) {
      return '';
    }

    return this.demo.strip() === null
      ? `Filamentry ${version}`
      : `Filamentry ${version}, with demo data`;
  });

  /** The line under each row, by its path. */
  private readonly lines = computed<Record<string, string>>(() => {
    const backups = this.storage.data()?.backups;
    const health = this.health.data();
    const problem = storageProblemLine({ health, backups, disk: this.disk() });
    const folders = offlineFoldersLine(health);

    return {
      '/ai': aiStatusLine(this.ai.data()),
      '/storage': problem ?? lastBackupLine(backups, this.clock.now()),
      ...(folders ? { '/settings': folders } : {}),
    };
  });

  constructor() {
    const viewport = inject(Viewport);
    const router = inject(Router);

    // Also when the window grows while the page is open.
    effect(() => {
      if (!viewport.isPhone()) {
        void router.navigateByUrl('/', { replaceUrl: true });
      }
    });
  }

  protected lineOf(entry: ShellMenuEntry): string {
    return this.lines()[entry.path] ?? entry.hint ?? '';
  }
}
