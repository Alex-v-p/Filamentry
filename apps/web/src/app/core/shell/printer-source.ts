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

const LAST_SEEN_KEY = 'filamentry.printer-last-seen';

export interface LastSeen {
  /** When the printer last sent a status, on the clock of `clockOffsetMs`. */
  at: string;

  /** How far that clock was from this device's; the recording has a clock of its own. */
  clockOffsetMs: number;
}

export interface PrinterStatusSource {
  /** `null` while no printer is set up, `undefined` until that is known. */
  readonly snapshot: Signal<PrinterSnapshot | null | undefined>;

  /** Nothing is known because the server didn't answer as it should. */
  readonly isUnanswered?: Signal<boolean>;

  /**
   * When the printer last sent a status, also from before a reload, for "last seen" while the
   * server is away. `null` when it never did.
   */
  readonly lastSeen?: Signal<LastSeen | null>;

  /** Keeps asking until the caller is destroyed. Call in an injection context. */
  watch?(): void;
}

export function apiPrinterStatusSource(): PrinterStatusSource {
  const snapshot = signal<PrinterSnapshot | null | undefined>(undefined);
  const isUnanswered = signal(false);
  const lastSeen = signal(readLastSeen());

  inject(SessionCache).register(() => {
    snapshot.set(undefined);
    isUnanswered.set(false);
    lastSeen.set(keepLastSeen(null));
  });

  return {
    snapshot,
    isUnanswered,
    lastSeen,
    watch: () => {
      const api = inject(ApiClient);
      const connection = inject(Connection);
      const poller = inject(Polling).watch('printer-status', {
        load: () => loadSnapshot(api),
        intervalMs: REFRESH_MS,
        timeoutMs: ANSWER_WITHIN_MS,
        onData: (data) => {
          snapshot.set(data);
          lastSeen.set(keepLastSeen(lastSeenIn(data)));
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

function lastSeenIn(snapshot: PrinterSnapshot | null): LastSeen | null {
  if (!snapshot?.lastStatusAt) {
    return null;
  }

  return { at: snapshot.lastStatusAt, clockOffsetMs: snapshot.clockOffsetMs ?? 0 };
}

/** Only the time and its clock are kept. Storage can be blocked; "last seen" is then left out. */
function keepLastSeen(lastSeen: LastSeen | null): LastSeen | null {
  try {
    if (lastSeen === null) {
      localStorage.removeItem(LAST_SEEN_KEY);
    } else {
      localStorage.setItem(LAST_SEEN_KEY, JSON.stringify(lastSeen));
    }
  } catch {
    // Nothing to do without storage.
  }

  return lastSeen;
}

function readLastSeen(): LastSeen | null {
  try {
    const stored = localStorage.getItem(LAST_SEEN_KEY);

    return stored === null ? null : (JSON.parse(stored) as LastSeen);
  } catch {
    return null;
  }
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
