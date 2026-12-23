/**
 * The printer status from the API's stored observations. The browser only reads them; it never
 * talks to a printer.
 */
import { Signal, effect, inject, signal, untracked } from '@angular/core';
import { Observable, map, of, switchMap } from 'rxjs';

import { ApiClient } from '../api/api-client';
import { Polling } from '../data/poller';
import { SessionCache } from '../data/session-cache';
import { Connection } from './connection';
import {
  AttemptView,
  PrinterView,
  choosePrinter,
  isFailureHandled,
  isPrintUnderWay,
  lastPrintOf,
  newestEnded,
  snapshotOf,
} from './printer-snapshot';
import type { LastPrint, PrinterSnapshot } from './printer-status';

/**
 * How often the header asks while the page is visible: docs/design/D0.md, "Freshness". Often
 * enough that a status doesn't turn stale between two answers.
 */
const REFRESH_MS = 5_000;

/** Without an answer by then the request counts as failed, well before the status is stale. */
const ANSWER_WITHIN_MS = 10_000;

/** Enough to get past a running print and a few hand-logged ones. */
const RECENT_PRINTS = 10;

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
  return api.get('/api/v1/printer/printers').pipe(
    switchMap(({ items }) => {
      const printer = choosePrinter(items);

      if (!printer) {
        return of(null);
      }

      const receivedAtMs = Date.now();

      return loadLastPrint(api, printer).pipe(
        map((lastPrint) => snapshotOf(printer, lastPrint, receivedAtMs)),
      );
    }),
  );
}

function loadLastPrint(api: ApiClient, printer: PrinterView): Observable<LastPrint | null> {
  if (isPrintUnderWay(printer)) {
    return of(null);
  }

  return api
    .get('/api/v1/printer/attempts', {
      query: { printer_id: printer.id, limit: RECENT_PRINTS },
    })
    .pipe(switchMap(({ items }) => loadResult(api, newestEnded(items, printer.now))));
}

/** Only a failure needs its alerts: it stays on screen until they are handled. */
function loadResult(api: ApiClient, attempt: AttemptView | null): Observable<LastPrint | null> {
  if (!attempt) {
    return of(null);
  }

  if (attempt.state !== 'failed') {
    return of(lastPrintOf(attempt, true));
  }

  // Without the kind the API leaves out a muted one, and a muted failure is still not handled.
  return api
    .get('/api/v1/alerts', { query: { attempt_id: attempt.id, kind: ['printer_failure'] } })
    .pipe(map(({ items }) => lastPrintOf(attempt, isFailureHandled(attempt, items))));
}
