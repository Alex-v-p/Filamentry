import { Injectable, Signal, computed, effect, inject, signal, untracked } from '@angular/core';

import { ApiClient } from '../api/api-client';
import type { components } from '../api/generated/api';
import { Polling } from '../data/poller';
import { Connection } from '../shell/connection';

/** Which text the demo strip shows. */
export type DemoStrip = 'demo' | 'demo-marked' | 'own-printer' | 'off';

type SystemInfo = components['schemas']['SystemInfo'];

/** How often the server is asked while the page is visible: docs/design/D0.md, "Freshness". */
const REFRESH_MS = 30_000;

/** A failed read is tried again sooner: simulated data must never pass for real. */
const RETRY_MS = 10_000;

/** What the server says about sample data and the printer source. */
@Injectable({ providedIn: 'root' })
export class DemoState {
  private readonly info = signal<SystemInfo | null>(null);

  /**
   * Null shows no strip from here.
   *
   * ASSUMPTION(demo-state): the API only says whether sample data is loaded, not which printer
   * source is used or whether marks show. Until it does, loaded sample data means the first text,
   * with no marks and no full dates.
   */
  readonly strip: Signal<DemoStrip | null> = computed(() => (this.info()?.demo ? 'demo' : null));

  /** Whether demo items carry the "Demo" mark. */
  readonly showsMarks: Signal<boolean> = signal(false);

  /** Whether demo items show full dates with the year, never "today" or an age. */
  readonly usesFullDates: Signal<boolean> = signal(false);

  /**
   * Asks now, every 30 s while visible and after a lost connection, until the caller is destroyed.
   * Call in an injection context.
   */
  watch(): void {
    const api = inject(ApiClient);
    const connection = inject(Connection);
    const poller = inject(Polling).watch('system-info', {
      load: () => api.get('/api/v1/system/info'),
      intervalMs: REFRESH_MS,
      onData: (info) => this.info.set(info),
    });

    // The server may have restarted with other data.
    effect(() => {
      if (connection.restored() > 0) {
        untracked(() => poller.refresh());
      }
    });

    effect((onCleanup) => {
      if (poller.problem() === null) {
        return;
      }

      const retry = setTimeout(() => poller.refresh(), RETRY_MS);

      onCleanup(() => clearTimeout(retry));
    });
  }
}
