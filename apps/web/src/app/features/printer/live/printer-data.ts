/**
 * What the Printer page asks the server: the page itself every 5 s while visible, and around it the
 * alerts of the headline's print, the camera check's switches and the next try of a full printer.
 */
import { Injectable, computed, inject, untracked } from '@angular/core';
import { Observable, forkJoin, map, of, switchMap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { keepFresh } from '../../../core/data/freshness';
import { Polling } from '../../../core/data/poller';
import { createResource } from '../../../core/data/resource';
import { DemoState } from '../../../core/demo/demo-state';
import { Clock } from '../../../core/format/clock';
import { parseInstant } from '../../../core/format/instant';
import { ServerClock } from '../../../core/format/server-clock';
import { Connection } from '../../../core/shell/connection';
import { TELEMETRY_THRESHOLDS } from '../../../core/live/reading';
import { isStatusLost, lastReadings } from './last-status';
import type { PrinterPageData } from './page-types';
import { headlineState, isEndedState } from './page-view';
import type { NotedAlert } from './print-notes';

const PAGE_EVERY_MS = 5_000;

const AI_EVERY_MS = 30_000;

@Injectable()
export class PrinterData {
  private readonly api = inject(ApiClient);

  private readonly connection = inject(Connection);

  private readonly clock = inject(Clock);

  private readonly demo = inject(DemoState);

  private readonly serverClock = inject(ServerClock);

  private readonly poller = inject(Polling).watch<PrinterPageData>('printer-page', {
    load: () => this.api.get('/api/v1/printer/page'),
    intervalMs: PAGE_EVERY_MS,
    maxBackoffMs: 10_000,
    timeoutMs: 15_000,
  });

  readonly page = this.poller.data;

  readonly problem = this.poller.problem;

  /** Also false when the server keeps answering with an error: nothing on the page is new then. */
  readonly isAppReached = computed(() => {
    const problem = this.poller.problem();

    if (this.connection.isOffline() || problem?.isConnectionProblem) {
      return false;
    }

    const answerAgeMs = this.clock.now() - (this.poller.updatedAt() ?? this.clock.now());

    return problem === null || answerAgeMs <= TELEMETRY_THRESHOLDS.staleAfterS * 1000;
  });

  /** "Now" on the printer's clock, which is the recording's own clock in the demo. */
  readonly nowMs = computed(() => {
    const printerNow = parseInstant(this.page()?.printer?.now);
    const receivedAt = this.poller.updatedAt();

    if (printerNow === null || receivedAt === null) {
      return this.clock.now() + this.serverClock.offsetMs();
    }

    return this.clock.now() + (printerNow - receivedAt);
  });

  /** No reading of the printer counts as current, whatever the headline says. */
  readonly isStatusLost = computed(() => {
    const page = this.page();

    return !this.isAppReached() || (!!page && isStatusLost(page, this.nowMs()));
  });

  /** To show apart with their time while the status is lost. */
  readonly lastReadings = computed(() => {
    const page = this.page();

    return page && this.isStatusLost() ? lastReadings(page) : null;
  });

  private readonly connectingDemo = computed(() => {
    const page = this.page();

    if (page?.state !== 'connecting') {
      return null;
    }

    if (page.printer) {
      return page.printer.simulated && !page.printer.camera.has_frame ? page.printer.id : null;
    }

    const strip = this.demo.strip();

    return strip === 'demo' || strip === 'demo-marked' ? 'demo' : null;
  });

  private readonly connectingSince = computed(() =>
    this.connectingDemo() === null ? null : untracked(this.clock.now),
  );

  readonly state = computed(() => {
    const page = this.page();
    const contact = { isAppReached: this.isAppReached(), isStatusLost: this.isStatusLost() };

    if (!page) {
      return null;
    }

    const state = headlineState(page, contact);
    const since = this.connectingSince();

    const waitedLongEnough =
      since !== null && this.clock.now() - since >= TELEMETRY_THRESHOLDS.staleAfterS * 1000;

    return state === 'connecting' && waitedLongEnough ? 'demo_unavailable' : state;
  });

  private readonly headlineId = computed(() => this.page()?.headline?.id);

  private readonly endedId = computed(() => {
    const state = this.state();

    return state && isEndedState(state) ? this.headlineId() : undefined;
  });

  private readonly alertsResource = createResource({
    params: () => this.headlineId(),
    load: (attemptId) => this.alertsOf(attemptId),
  });

  readonly alerts = computed<readonly NotedAlert[]>(() => this.alertsResource.data() ?? []);

  private readonly timelineResource = createResource({
    params: () => this.endedId(),
    load: (attemptId) =>
      this.api.get('/api/v1/printer/attempts/{attempt_id}/timeline', {
        path: { attempt_id: attemptId },
        query: { limit: 100 },
      }),
  });

  /** Null when they couldn't be loaded, undefined while they are on their way. */
  readonly stretches = computed(() => {
    const items = this.timelineResource.data()?.items;

    return items ?? (this.timelineResource.problem() ? null : undefined);
  });

  private readonly aiResource = createResource({
    params: () => (this.headlineId() ? true : undefined),
    load: () => this.api.get('/api/v1/ai/detection'),
  });

  readonly detection = this.aiResource.data;

  private readonly fullPrinterId = computed(() =>
    this.state() === 'no_free_connection' ? this.page()?.printer?.id : undefined,
  );

  private readonly connectionResource = createResource({
    params: () => this.fullPrinterId(),
    load: (printerId) =>
      this.api.get('/api/v1/printer/printers/{printer_id}/connection', {
        path: { printer_id: printerId },
      }),
  });

  readonly nextTryAt = computed(() => this.connectionResource.data()?.status.next_try_at ?? null);

  constructor() {
    keepFresh(this.alertsResource, { everyMs: PAGE_EVERY_MS });
    keepFresh(this.timelineResource);
    keepFresh(this.aiResource, { everyMs: AI_EVERY_MS });
    keepFresh(this.connectionResource, { everyMs: PAGE_EVERY_MS });
  }

  reload(): void {
    this.poller.refresh();
  }

  /** A problem seen by the camera is only a note from two pictures on, which its detail counts. */
  private alertsOf(attemptId: string): Observable<NotedAlert[]> {
    return this.api.get('/api/v1/alerts', { query: { attempt_id: attemptId, limit: 50 } }).pipe(
      switchMap(({ items }) => {
        if (items.length === 0) {
          return of([]);
        }

        return forkJoin(
          items.map((alert) => {
            const isOpenProblem = alert.category === 'visual_failure' && alert.state !== 'closed';

            if (!isOpenProblem) {
              return of({ alert, pictures: 0 });
            }

            return this.api
              .get('/api/v1/alerts/{alert_id}', { path: { alert_id: alert.id } })
              .pipe(map((detail) => ({ alert, pictures: detail.finding_count })));
          }),
        );
      }),
    );
  }
}
