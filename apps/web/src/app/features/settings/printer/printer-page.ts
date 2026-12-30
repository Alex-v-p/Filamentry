import { Component, DestroyRef, computed, effect, inject, signal, untracked } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { Observable, forkJoin, map } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { ApiProblem } from '../../../core/api/problem';
import { createResource } from '../../../core/data/resource';
import { Clock } from '../../../core/format/clock';
import { formatTime, parseInstant } from '../../../core/format/instant';
import { PendingSaves } from '../../../core/saves/pending-saves';
import type { SaveEnd, TrackedSave } from '../../../core/saves/tracked-save';
import { Connection } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import {
  LoadContent,
  LoadSkeleton,
  LoadState,
  SkeletonRows,
  Status,
} from '../../../shared/ui/feedback';
import { SubmitFeedback, SubmitSummary } from '../../../shared/ui/forms';
import { Icon } from '../../../shared/ui/icon/icon';
import { Surfaces } from '../../../shared/ui/surface';
import { DEMO_SLOTS_NOTE } from '../../filament/text/slot-text';
import { GuideLink } from '../../guide/guide-link';
import { ask } from '../ask-dialog';
import { SectionTitle } from '../section-title';
import { SettingsFrame } from '../settings-frame';
import { LiveValue, signalValue, slotsValue } from './live-values';

const REFRESH_MS = 5_000;

const PAUSE_MS = 60 * 60_000;

/**
 * The printer settings (F20, F36 to F38): that Filamentry only watches, what the source gives now
 * and pausing. Choosing the source needs an API that doesn't exist yet.
 */
@Component({
  selector: 'app-printer-settings-page',
  imports: [
    Button,
    GuideLink,
    Icon,
    LoadContent,
    LoadSkeleton,
    LoadState,
    RouterLink,
    SectionTitle,
    SettingsFrame,
    SkeletonRows,
    Status,
    SubmitSummary,
  ],
  templateUrl: './printer-page.html',
})
export class PrinterPage {
  private readonly api = inject(ApiClient);

  private readonly pending = inject(PendingSaves);

  private readonly destroyed = inject(DestroyRef);

  private readonly surfaces = inject(Surfaces);

  private readonly router = inject(Router);

  private readonly clock = inject(Clock);

  private readonly connection = inject(Connection);

  protected readonly demoSlotsNote = DEMO_SLOTS_NOTE;

  protected readonly printing = createResource({
    params: () => 'settings-printer',
    load: () => this.read(),
  });

  protected readonly rows = computed<{ name: string; value: LiveValue }[]>(() => {
    const data = this.printing.data();
    const printer = data?.page.printer;

    if (!data || !printer) {
      return [];
    }

    // The printer's clock, moved on by the time since this answer came.
    const elapsed = this.clock.now() - (this.printing.updatedAt() ?? this.clock.now());
    const nowMs = parseInstant(printer.now)! + Math.max(0, elapsed);
    const { camera, status, channels } = printer;

    return [
      { name: 'Status', value: signalValue(status.state, status.observed_at, nowMs, 'check') },
      {
        name: 'Camera',
        value: camera.has_frame
          ? signalValue(camera.state, camera.received_at, nowMs, 'cam')
          : { kind: 'warn' as const, icon: 'camoff' as const, words: 'No camera picture' },
      },
      { name: 'Slots', value: slotsValue(data.slots, channels.value?.length ?? null) },
      {
        name: 'Filament weight',
        value: { kind: 'none' as const, icon: 'minus' as const, words: 'Not supported' },
      },
    ];
  });

  protected readonly pausedUntil = computed(() =>
    formatTime(this.printing.data()?.page.watching_paused_until),
  );

  private readonly monitoringSave = signal<TrackedSave<unknown> | null>(null);

  private pendingPrinterId: string | null = null;

  private approvedPauseFor: string | null = null;

  protected readonly monitoring = new SubmitFeedback({
    validate: () =>
      this.connection.isOffline()
        ? [{ message: 'No connection. Reconnect to change monitoring.' }]
        : [],
    noAnswer: () => this.monitoringSave()?.isWaiting() ?? false,
    checkAgain: async () => {
      const save = this.monitoringSave();
      if (save) {
        await this.pending.lookUp(save);
      }
    },
    submit: () => this.changeMonitoring(),
  });

  protected readonly savingMonitoring = computed(
    () => this.monitoringSave() !== null && !this.monitoring.waiting(),
  );

  constructor() {
    effect(() => {
      const printerId = this.printing.data()?.page.printer?.id;
      if (printerId) {
        untracked(() => this.restoreMonitoring(printerId));
      }
    });

    const timer = setInterval(() => {
      if (!this.printing.busy() && document.visibilityState !== 'hidden') {
        this.printing.reload();
      }
    }, REFRESH_MS);

    this.destroyed.onDestroy(() => {
      clearInterval(timer);
      this.keepMonitoring();
    });
  }

  private async askToPause(printerId: string, now: string): Promise<void> {
    const until = formatTime(new Date(parseInstant(now)! + PAUSE_MS).toISOString());

    const agreed = await ask(this.surfaces, {
      title: 'Pause monitoring for 1 hour?',
      paragraphs: [
        `Filamentry lets go of the printer until ${until}. A running print goes on. ` +
          'You get no alerts, also not when a print fails.',
      ],
      stay: 'Keep watching',
      go: 'Pause monitoring',
    });

    if (agreed && !this.destroyed.destroyed) {
      // The confirmation applies to this printer and this submission only.
      this.approvedPauseFor = printerId;
      try {
        await this.monitoring.submit();
      } finally {
        this.approvedPauseFor = null;
      }
    }
  }

  private async changeMonitoring(): Promise<void> {
    const printer = this.printing.data()?.page.printer;
    if (!printer) {
      throw new ApiProblem({
        kind: 'problem',
        status: 404,
        code: 'printer_missing',
        detail: 'The monitored printer is unavailable. Check the printer settings.',
      });
    }

    this.restoreMonitoring(printer.id);
    if (this.monitoringSave()) {
      return;
    }

    const approvedPause = this.approvedPauseFor;
    if (approvedPause && approvedPause !== printer.id) {
      throw new ApiProblem({
        kind: 'problem',
        status: 409,
        code: 'printer_changed',
        detail: 'The monitored printer changed. Check it and try again.',
      });
    }
    if (approvedPause && printer.monitoring_paused) {
      return;
    }

    const paused = !printer.monitoring_paused;
    if (paused && !approvedPause) {
      // The question can close before its address has settled. Keep the action usable meanwhile.
      void this.askToPause(printer.id, printer.now);
      return;
    }

    const save = this.pending.startQuick(
      paused ? { paused, length: 'hour' as const } : { paused },
      (body, idempotencyKey): Observable<unknown> =>
        this.api.put('/api/v1/printer/printers/{printer_id}/monitoring', {
          path: { printer_id: printer.id },
          body,
          idempotencyKey,
        }),
    );
    this.pendingPrinterId = printer.id;
    this.monitoringSave.set(save);
    const end = await save.send();

    if (end) {
      this.settleMonitoring(end);
    } else {
      this.followMonitoring(save);
    }
  }

  private keepMonitoring(): void {
    const save = this.monitoringSave();
    const printerId = this.pendingPrinterId;
    if (!save || !printerId || save.hasEnded || save.isForgotten) {
      return;
    }

    this.pending.keep({
      id: `settings-monitoring-${printerId}`,
      name: 'the monitoring change',
      title: 'Printer monitoring',
      about: 'Printer monitoring',
      contents: null,
      save,
      problem: null,
      reopen: () => void this.router.navigateByUrl('/settings/printer'),
      saved: () => undefined,
      released: () => undefined,
    });
  }

  private restoreMonitoring(printerId: string): void {
    if (this.monitoringSave()) {
      return;
    }
    const restored = this.pending.take<null, unknown>(`settings-monitoring-${printerId}`);
    if (restored?.save) {
      this.pendingPrinterId = printerId;
      this.monitoringSave.set(restored.save);
      this.followMonitoring(restored.save);
    } else if (restored?.problem) {
      this.monitoring.refuse(restored.problem);
      this.monitoring.present(false);
    }
  }

  private followMonitoring(save: TrackedSave<unknown>): void {
    void save.ended.then((outcome) => {
      this.settleMonitoring(outcome);
      if (!this.destroyed.destroyed && !this.monitoring.busy()) {
        this.monitoring.present(false);
      }
    });
  }

  private settleMonitoring(end: SaveEnd<unknown>): void {
    if (this.destroyed.destroyed) {
      return;
    }

    this.monitoringSave.set(null);
    this.pendingPrinterId = null;
    if (end.kind === 'done' || end.kind === 'removed') {
      this.printing.reload();
    } else {
      this.monitoring.refuse(end.problem);
    }
  }

  private read() {
    return forkJoin({
      demo: this.api.get('/api/v1/printer/demo-state'),
      page: this.api.get('/api/v1/printer/page'),
      // Of the source that is followed. The owner's own slots never go by the ID of the printer.
      filament: this.api.get('/api/v1/filament/slots'),
    }).pipe(
      map(({ demo, page, filament }) => ({
        source: demo.printer_source,
        page,
        slots: filament.slots,
        slotsSource: filament.source,
      })),
    );
  }
}
