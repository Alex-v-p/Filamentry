/**
 * The printer status from the API's stored observations. The browser only reads them; it never
 * talks to a printer.
 */
import { Signal, effect, inject, signal, untracked } from '@angular/core';
import { Observable, map } from 'rxjs';

import { ApiClient } from '../api/api-client';
import type { components } from '../api/generated/api';
import { Polling } from '../data/poller';
import { SessionCache } from '../data/session-cache';
import { parseInstant } from '../format/instant';
import { Connection } from './connection';
import type { LastPrint, PrinterSnapshot } from './printer-status';

type HeaderStatus = components['schemas']['HeaderStatus'];

/**
 * How often the header asks while the page is visible: docs/design/D0.md, "Freshness". Often
 * enough that a status doesn't turn stale between two answers.
 */
const REFRESH_MS = 5_000;

/** Without an answer by then the request counts as failed, well before the status is stale. */
const ANSWER_WITHIN_MS = 10_000;

export interface PrinterStatusSource {
  /** `null` while no printer is set up, `undefined` until that is known. */
  readonly snapshot: Signal<PrinterSnapshot | null | undefined>;

  /** Nothing is known because the server didn't answer as it should. */
  readonly isUnanswered?: Signal<boolean>;

  /** Keeps asking until the caller is destroyed. Call in an injection context. */
  watch?(): void;
}

export function apiPrinterStatusSource(): PrinterStatusSource {
  const snapshot = signal<PrinterSnapshot | null | undefined>(undefined);
  const isUnanswered = signal(false);

  inject(SessionCache).register(() => {
    snapshot.set(undefined);
    isUnanswered.set(false);
  });

  return {
    snapshot,
    isUnanswered,
    watch: () => {
      const api = inject(ApiClient);
      const connection = inject(Connection);
      const poller = inject(Polling).watch('printer-status', {
        load: () => loadSnapshot(api),
        intervalMs: REFRESH_MS,
        timeoutMs: ANSWER_WITHIN_MS,
        onData: (data) => {
          snapshot.set(data);
          isUnanswered.set(false);
        },
      });

      // With an earlier answer the status just ages; without one there is nothing to age.
      effect(() => {
        if (poller.problem() !== null) {
          untracked(() => isUnanswered.set(snapshot() === undefined));
        }
      });

      effect(() => {
        if (connection.restored() > 0) {
          untracked(() => poller.refresh());
        }
      });
    },
  };
}

function loadSnapshot(api: ApiClient): Observable<PrinterSnapshot | null> {
  return api
    .get('/api/v1/printer/status')
    .pipe(map((status) => (status ? snapshotOf(status, Date.now()) : null)));
}

/** `receivedAtMs` is this device's time when the answer came. */
function snapshotOf(status: HeaderStatus, receivedAtMs: number): PrinterSnapshot {
  return {
    watchingPausedUntil: status.watching_paused_until,
    watchingPaused: status.watching_paused,
    lastStatusAt: status.last_status_at,
    hasFreeConnection: status.has_free_connection,
    isOutdated: status.is_outdated,
    clockOffsetMs: parseInstant(status.now)! - receivedAtMs,
    state: status.state,
    percent: status.progress_pct,
    finishAt: status.finish_at,
    printName: status.print_name,
    lastPrint: status.last_print && lastPrintOf(status.last_print),
  };
}

function lastPrintOf(print: NonNullable<HeaderStatus['last_print']>): LastPrint | null {
  // For an unknown result the moment it was last seen printing, else when it was found to be over.
  const endedAt =
    print.result === 'unknown'
      ? (print.last_printing_at ?? print.first_after_at)
      : (print.first_after_at ?? print.last_printing_at);

  if (endedAt === null) {
    return null;
  }

  return {
    result: print.result,
    endedAt,
    name: print.name,
    endSeen: print.end_seen,
    lastPrintingAt: print.last_printing_at,
    firstAfterAt: print.first_after_at,
    alertHandled: print.alert_handled,
  };
}
