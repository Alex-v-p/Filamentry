import { Component, DestroyRef, computed, inject } from '@angular/core';
import { RouterLink } from '@angular/router';
import { forkJoin, map } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Clock } from '../../../core/format/clock';
import { formatTime, parseInstant } from '../../../core/format/instant';
import { SaveActions } from '../../../core/saves/save-actions';
import { Connection } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import {
  LoadContent,
  LoadSkeleton,
  LoadState,
  SkeletonRows,
  Status,
} from '../../../shared/ui/feedback';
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
  ],
  templateUrl: './printer-page.html',
})
export class PrinterPage {
  private readonly api = inject(ApiClient);

  private readonly saves = inject(SaveActions);

  private readonly surfaces = inject(Surfaces);

  private readonly clock = inject(Clock);

  protected readonly connection = inject(Connection);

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

  constructor() {
    const timer = setInterval(() => {
      if (!this.printing.busy() && document.visibilityState !== 'hidden') {
        this.printing.reload();
      }
    }, REFRESH_MS);

    inject(DestroyRef).onDestroy(() => clearInterval(timer));
  }

  protected async pause(): Promise<void> {
    const printer = this.printing.data()!.page.printer!;
    const until = formatTime(new Date(parseInstant(printer.now)! + PAUSE_MS).toISOString());

    const agreed = await ask(this.surfaces, {
      title: 'Pause monitoring for 1 hour?',
      paragraphs: [
        `Filamentry lets go of the printer until ${until}. A running print goes on. ` +
          'You get no alerts, also not when a print fails.',
      ],
      stay: 'Keep watching',
      go: 'Pause monitoring',
    });

    if (agreed) {
      this.setMonitoring(printer.id, true);
    }
  }

  protected watchAgain(): void {
    this.setMonitoring(this.printing.data()!.page.printer!.id, false);
  }

  private setMonitoring(printerId: string, paused: boolean): void {
    void this.saves.run({
      doing: paused ? 'pausing monitoring' : 'watching again',
      subject: printerId,
      notDone: paused ? 'Monitoring isn’t paused.' : 'Watching hasn’t started again.',
      send: (idempotencyKey) =>
        this.api.put('/api/v1/printer/printers/{printer_id}/monitoring', {
          path: { printer_id: printerId },
          body: paused ? { paused, length: 'hour' } : { paused },
          idempotencyKey,
        }),
      done: () => this.printing.reload(),
    });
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
