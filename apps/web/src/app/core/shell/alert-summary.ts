import { Signal, computed, effect, inject, signal, untracked } from '@angular/core';

import { ApiClient } from '../api/api-client';
import type { HomeAlerts } from '../api/quick-contracts';
import { Polling } from '../data/poller';
import { Connection } from './connection';

/** The bell comes as often as the printer status (docs/design/D7.md, "Refresh"). */
const REFRESH_MS = 5_000;

// Older responses have the unread count only. Keep the bell quiet until eligibility is known.
type AlertSummary = Partial<HomeAlerts>;

export interface AlertCountSource {
  /** `null` until a number was received once; afterwards the last one stays. */
  readonly count: Signal<number | null>;

  readonly failuresWhileMuted: Signal<number>;

  readonly failed?: Signal<boolean>;

  /** Keeps asking until the caller is destroyed. Call in an injection context. */
  watch(): void;

  /** Asks again now, after the owner changed something. */
  refresh?(): void;
}

/** The bell's numbers from the alerts API, which already leaves out what the bell doesn't count. */
export function alertSummarySource(): AlertCountSource {
  const summary = signal<AlertSummary | null>(null);
  const failed = signal(false);
  let askAgain: () => void = () => undefined;

  return {
    refresh: () => askAgain(),
    failed: failed.asReadonly(),
    count: computed(() => summary()?.actionable_count ?? null),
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

      effect(() => failed.set(poller.problem() !== null));

      effect(() => {
        if (connection.restored() > 0) {
          untracked(() => poller.refresh());
        }
      });
    },
  };
}
