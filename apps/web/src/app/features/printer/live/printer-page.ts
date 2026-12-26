/** The Printer page in every state (D6, "What the Printer page shows per state"). */
import { NgTemplateOutlet } from '@angular/common';
import { Component, computed, inject } from '@angular/core';
import { RouterLink } from '@angular/router';

import { formatTime, parseInstant } from '../../../core/format/instant';
import { shownMinutes } from '../../../core/format/duration';
import { Button } from '../../../shared/ui/button/button';
import { Status } from '../../../shared/ui/feedback/status';
import { Icon } from '../../../shared/ui/icon/icon';
import { Monitoring } from '../connection/monitoring';
import { ModelLinkCard } from '../link/model-link-card';
import { printerLinks } from '../printer-links';
import { CameraCheck, cameraCheckText } from './camera-check';
import { CameraPanel } from './camera-panel';
import { EarlierPrints } from './earlier-prints';
import { EndedFacts } from './ended-facts';
import { EndedPrintPlace } from './ended-print-place';
import { NoPrinter } from './no-printer';
import { headlineFacts, headlineText, isEndedState, stateText } from './page-view';
import { PlateBlock } from './plate-block';
import { PrintNote, printNotes } from './print-notes';
import { PrinterData } from './printer-data';
import { ProgressBlock } from './progress-block';
import { SlotsBlock } from './slots-block';
import { StillNeedsYou } from './still-needs-you';
import { agoText } from './words';

/** While these show, the camera check line says nothing (D6, "Camera check"). */
const WITHOUT_CAMERA_LINE = [
  'idle',
  'preparing',
  'app_not_reached',
  'monitoring_paused',
  'connecting',
];

@Component({
  selector: 'app-printer-page',
  imports: [
    Button,
    CameraPanel,
    EarlierPrints,
    EndedFacts,
    EndedPrintPlace,
    Icon,
    ModelLinkCard,
    NgTemplateOutlet,
    NoPrinter,
    PlateBlock,
    ProgressBlock,
    RouterLink,
    SlotsBlock,
    Status,
    StillNeedsYou,
  ],
  providers: [PrinterData],
  host: { class: 'col g32' },
  templateUrl: './printer-page.html',
})
export class PrinterPage {
  protected readonly data = inject(PrinterData);

  private readonly monitoring = inject(Monitoring);

  protected readonly links = printerLinks;

  protected readonly page = this.data.page;

  protected readonly state = this.data.state;

  protected readonly facts = computed(() =>
    headlineFacts(this.page()!, this.data.isAppReached(), this.data.nowMs()),
  );

  protected readonly headline = computed(() => headlineText(this.facts()));

  protected readonly text = computed(() => {
    const paused = this.data
      .alerts()
      .find((one) => one.alert.category === 'needs_attention' && one.alert.state !== 'closed');

    return stateText({
      page: this.page()!,
      state: this.state()!,
      nowMs: this.data.nowMs(),
      pausedAt: paused?.alert.started_at ?? null,
      nextTryAt: this.data.nextTryAt(),
    });
  });

  protected readonly printer = computed(() => this.page()?.printer ?? null);

  protected readonly isOffline = computed(() => this.state() === 'app_not_reached');

  protected readonly isEnded = computed(() => isEndedState(this.state()!));

  /** The print of which the result form would stand here; a folded one is in the note instead. */
  protected readonly endedPrint = computed(() => {
    const print = this.page()?.headline;
    const isWaiting = print && print.confirmed_at === null && !print.form_is_folded;

    return this.isEnded() && isWaiting ? print : null;
  });

  protected readonly notes = computed<PrintNote[]>(() =>
    printNotes({
      page: this.page()!,
      state: this.state()!,
      alerts: this.data.alerts(),
      nowMs: this.data.nowMs(),
    }),
  );

  protected readonly contactNotes = computed(() => this.notes().filter((n) => n.isContactLost));

  protected readonly otherNotes = computed(() => this.notes().filter((n) => !n.isContactLost));

  protected readonly cameraLine = computed(() => {
    const hasCamera = this.printer()?.camera.state !== 'unsupported';

    if (!hasCamera || this.isEnded() || WITHOUT_CAMERA_LINE.includes(this.state()!)) {
      return null;
    }

    return cameraCheckText(this.cameraCheck());
  });

  protected readonly statusAge = computed(() => {
    const printer = this.printer();

    if (printer?.monitoring_paused) {
      return null;
    }

    const at = printer?.status.observed_at ?? this.page()?.last_known?.received_at;
    const age = agoText(at, this.data.nowMs());
    const seenAt = parseInstant(at);

    if (seenAt === null || age === null) {
      return null;
    }

    if (this.state() === 'status_lost' || this.isOffline()) {
      const minutes = shownMinutes(Math.max(0, (this.data.nowMs() - seenAt) / 1000));

      return { kind: 'warn' as const, words: `No status for ${minutes} min` };
    }

    return { kind: 'ok' as const, words: `Status from ${age}` };
  });

  protected readonly cameraAge = computed(() => {
    const printer = this.printer();
    const age = printer?.monitoring_paused
      ? null
      : agoText(printer?.camera.received_at, this.data.nowMs());

    return age === null ? null : `Camera from ${age}`;
  });

  protected readonly ages = computed(
    () => [this.statusAge()?.words, this.cameraAge()].filter((part) => !!part).join(', ') || null,
  );

  protected readonly pausedUntil = computed(() => formatTime(this.page()?.watching_paused_until));

  protected readonly isUnverified = computed(() => {
    const printer = this.printer();

    return !!printer && !printer.verified_hardware && !printer.simulated;
  });

  protected watchAgain(): void {
    void this.monitoring.watchAgain(this.printer()!.id, () => this.data.reload());
  }

  protected tryNow(): void {
    void this.monitoring.lookNow(this.printer()!.id, () => this.data.reload());
  }

  private cameraCheck(): CameraCheck {
    const detection = this.data.detection();
    const found = this.data
      .alerts()
      .find((one) => one.alert.category === 'visual_failure' && one.alert.state !== 'closed');
    let unavailable: CameraCheck['unavailable'] = null;

    if (detection?.model_state === 'switched_off') {
      unavailable = 'ai_off';
    } else if (detection && !detection.enabled) {
      unavailable = 'detection_off';
    } else if (detection?.model_state === 'unreachable') {
      unavailable = 'ai_silent';
    }

    return {
      unavailable,
      possible: found ? { what: found.alert.title, at: found.alert.first_observed_at } : null,
      coverage: null,
      isStatusFresh: this.state() !== 'status_lost',
    };
  }
}
