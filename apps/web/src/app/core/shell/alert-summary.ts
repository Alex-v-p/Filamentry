import { Signal, computed, effect, inject, signal, untracked } from '@angular/core';

import { ApiClient } from '../api/api-client';
import type { components } from '../api/generated/api';
import { Polling } from '../data/poller';
import { Connection } from './connection';

/** How often the bell asks while the page is visible: docs/design/D0.md, "Freshness". */
const REFRESH_MS = 30_000;

type AlertSummary = components['schemas']['AlertSummary'];

export interface AlertCountSource {
  /** `null` until a number was received once; afterwards the last one stays. */
  readonly count: Signal<number | null>;

  readonly failuresWhileMuted: Signal<number>;

  /** Keeps asking until the caller is destroyed. Call in an injection context. */
  watch(): void;

  /** Asks again now, after the owner changed something. */
  refresh?(): void;
}

/** The bell's numbers from the alerts API, which already leaves out what the bell doesn't count. */
export function alertSummarySource(): AlertCountSource {
  const summary = signal<AlertSummary | null>(null);
  let askAgain: () => void = () => undefined;

  return {
    refresh: () => askAgain(),
    count: computed(() => summary()?.new_count ?? null),
    failuresWhileMuted: computed(() => summary()?.failures_while_muted ?? 0),
    watch: () => {
      const api = inject(ApiClient);
      const connection = inject(Connection);
      const poller = inject(Polling).watch('alert-summary', {
        load: () => api.get('/api/v1/alerts/summary'),
        intervalMs: REFRESH_MS,
        onData: (data) => summary.set(data),
      });

      askAgain = () => poller.refresh();

      effect(() => {
        if (connection.restored() > 0) {
          untracked(() => poller.refresh());
        }
      });
    },
  };
}
