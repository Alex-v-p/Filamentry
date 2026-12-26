/** "Connection details" (J10, J31): status and camera apart, what the printer can tell, pausing. */
import { Component, computed, inject, signal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { keepFresh } from '../../../core/data/freshness';
import { createResource } from '../../../core/data/resource';
import { Clock } from '../../../core/format/clock';
import { formatTime, parseInstant } from '../../../core/format/instant';
import { ServerClock } from '../../../core/format/server-clock';
import { Connection } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import { LoadContent, LoadSkeleton, LoadState, Status } from '../../../shared/ui/feedback';
import { Icon } from '../../../shared/ui/icon/icon';
import { Surfaces } from '../../../shared/ui/surface';
import { ABILITY_WORDS, Details, streamRows, streamState, supportRows } from './connection-words';
import { Monitoring, PauseLength } from './monitoring';
import { PAUSE_TITLES, PauseData, PauseDialog } from './pause-dialog';

const EVERY_MS = 5_000;

const HOUR_MS = 3_600_000;

const LENGTHS: [PauseLength, string][] = [
  ['hour', '1 hour'],
  ['morning', 'Until tomorrow'],
  ['until_on', 'Until I turn it on'],
];

@Component({
  selector: 'app-connection-page',
  imports: [Button, Icon, LoadContent, LoadSkeleton, LoadState, Status],
  host: { class: 'col g32' },
  templateUrl: './connection-page.html',
})
export class ConnectionPage {
  private readonly api = inject(ApiClient);

  private readonly clock = inject(Clock);

  private readonly serverClock = inject(ServerClock);

  private readonly monitoring = inject(Monitoring);

  private readonly surfaces = inject(Surfaces);

  protected readonly connection = inject(Connection);

  protected readonly lengths = LENGTHS;

  protected readonly abilityWords = ABILITY_WORDS;

  protected readonly length = signal<PauseLength>('hour');

  /** Says which printer is followed. */
  protected readonly page = createResource({
    params: () => true,
    load: () => this.api.get('/api/v1/printer/page'),
  });

  private readonly printerId = computed(() => this.page.data()?.printer?.id);

  protected readonly hasNoPrinter = computed(() => this.page.data()?.printer === null);

  protected readonly details = createResource<string, Details>({
    params: () => this.printerId(),
    load: (printerId) =>
      this.api.get('/api/v1/printer/printers/{printer_id}/connection', {
        path: { printer_id: printerId },
      }),
  });

  /** On the clock of the printer, which the recording has of its own. */
  private readonly nowMs = computed(() => {
    const printerNow = parseInstant(this.details.data()?.printer.now);
    const receivedAt = this.details.updatedAt();

    if (printerNow === null || receivedAt === null) {
      return this.clock.now() + this.serverClock.offsetMs();
    }

    return this.clock.now() + (printerNow - receivedAt);
  });

  /** After a failed refresh the page keeps the last answer, which then says nothing about now. */
  private readonly isCurrent = computed(
    () => !this.connection.isOffline() && this.details.problem() === null,
  );

  protected readonly cards = computed(() => {
    const details = this.details.data();

    if (!details) {
      return [];
    }

    const streams = [
      { title: 'Status', stream: details.status, isCamera: false },
      ...(details.camera ? [{ title: 'Camera', stream: details.camera, isCamera: true }] : []),
    ];

    return streams.map(({ title, stream, isCamera }) => ({
      title,
      state: streamState(stream, {
        isCamera,
        isPaused: details.printer.monitoring_paused,
        isCurrent: this.isCurrent(),
        isPrinting: details.printer.active_attempt_id !== null,
        nowMs: this.nowMs(),
      }),
      rows: streamRows(stream, isCamera, this.nowMs()),
    }));
  });

  protected readonly support = computed(() => {
    const details = this.details.data();

    if (!details) {
      return [];
    }

    return supportRows(details, this.isCurrent() && !details.printer.monitoring_paused);
  });

  protected readonly pausedUntil = computed(() => {
    const details = this.details.data();

    if (!details?.printer.monitoring_paused) {
      return null;
    }

    const until = formatTime(details.watching_paused_until);

    return until === null ? 'until you turn it on' : `until ${until}`;
  });

  protected readonly canTryNow = computed(() => {
    const details = this.details.data();

    return details !== undefined && details.status.problem !== null && this.pausedUntil() === null;
  });

  constructor() {
    keepFresh(this.details, { everyMs: EVERY_MS });
  }

  protected diagnosticFile(printerId: string): string {
    return `/api/v1/printer/printers/${printerId}/diagnostic-file`;
  }

  protected async pause(printerId: string, origin: EventTarget | null): Promise<void> {
    const length = this.length();
    const until = new Date(this.clock.now() + this.serverClock.offsetMs() + HOUR_MS);
    const answer = await this.surfaces.open<PauseDialog, PauseData, true>(PauseDialog, {
      kind: 'dialog',
      title: PAUSE_TITLES[length],
      origin: origin as HTMLElement,
      data: { length, until: formatTime(until.toISOString())! },
    }).closed;

    if (answer) {
      await this.monitoring.pause(printerId, length, () => this.details.reload());
    }
  }

  protected watchAgain(printerId: string): void {
    void this.monitoring.watchAgain(printerId, () => this.details.reload());
  }

  protected tryNow(printerId: string): void {
    void this.monitoring.lookNow(printerId, () => this.details.reload());
  }
}
