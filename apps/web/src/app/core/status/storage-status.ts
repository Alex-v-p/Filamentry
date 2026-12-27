import { Injectable, effect, inject, signal, untracked } from '@angular/core';

import { ApiClient } from '../api/api-client';
import type { components } from '../api/generated/api';
import { Poller, Polling } from '../data/poller';
import { SessionCache } from '../data/session-cache';
import { Connection } from '../shell/connection';

export type DiskState = components['schemas']['DiskStateOut'];

/** As often as health is asked: docs/design/D9.md, "Health". */
const REFRESH_MS = 30_000;

/** Whether there is room and the files can be reached, for the bars and the short lines. */
@Injectable({ providedIn: 'root' })
export class StorageStatus {
  private readonly answer = signal<DiskState | null>(null);

  /** Null while nothing is known, which shows no bar. */
  readonly disk = this.answer.asReadonly();

  private poller: Poller<DiskState> | null = null;

  constructor() {
    inject(SessionCache).register(() => this.answer.set(null));
  }

  /**
   * Asks now, every 30 s while visible and after a lost connection, until the caller is destroyed.
   * Call in an injection context.
   */
  watch(): void {
    const api = inject(ApiClient);
    const connection = inject(Connection);

    this.poller = inject(Polling).watch('storage-state', {
      load: () => api.get('/api/v1/storage/state'),
      intervalMs: REFRESH_MS,
      onData: (disk) => this.answer.set(disk),
    });

    effect(() => {
      if (connection.restored() > 0) {
        untracked(() => this.refresh());
      }
    });
  }

  /** Asks now, for example after clearing made room. */
  refresh(): void {
    this.poller?.refresh();
  }
}
