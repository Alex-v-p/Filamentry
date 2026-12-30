/** The Printer page in every state (D6, "What the Printer page shows per state"). */
import { ResultReceipt } from '../../../shared/prints/result-form/result-receipt';
import { NgTemplateOutlet } from '@angular/common';
import { Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { keepFresh } from '../../../core/data/freshness';
import { QuickPrintActions } from '../../../shared/prints/result-form/quick-print-actions';
import { formatDuration } from '../../../core/format/duration';
import { formatTime, parseInstant } from '../../../core/format/instant';
import { CAMERA_THRESHOLDS } from '../../../core/live/reading';
import { shownMinutes } from '../../../core/format/duration';
import { printGramsText } from '../../../shared/prints/result-form/print-grams';
import type { ResultFormOutcome } from '../../../shared/prints/result-form/result-form-types';
import { SavedMessages } from '../../../shared/prints/result-form/saved-messages';
import { printName } from '../../../shared/prints/result-form/words';
import { PrintForms } from '../prints/print-forms';
import { Button } from '../../../shared/ui/button/button';
import { Status } from '../../../shared/ui/feedback/status';
import { Icon } from '../../../shared/ui/icon/icon';
import { MovesFocusOn } from '../../../shared/ui/surface';
import { Monitoring } from '../connection/monitoring';
import { ModelLinkCard } from '../link/model-link-card';
import { printerLinks } from '../printer-links';
import { CameraCheck, cameraCheckText } from './camera-check';
import { CameraPanel } from './camera-panel';
import { EarlierPrints } from './earlier-prints';
import { EndedFacts } from './ended-facts';
import { EndedPrintPlace } from './ended-print-place';
import { statusReceivedAt } from './last-status';
import { ManualPrints } from './manual-prints';
import { NextInPlan } from './next-in-plan';
import { NoPrinter } from './no-printer';
import { headlineFacts, headlineText, isEndedState, stateText } from './page-view';
import type { PrintData, PrinterData as Printer } from './page-types';
import { PlateBlock } from './plate-block';
import { PrintNote, printNotes } from './print-notes';
import { PrinterData } from './printer-data';
import { ProgressBlock } from './progress-block';
import { SlotsBlock } from './slots-block';
import { StillNeedsYou } from './still-needs-you';
import { ageText, agoText } from './words';

/** While these show, the camera check line says nothing (D6, "Camera check"). */
const WITHOUT_CAMERA_LINE = [
  'idle',
  'preparing',
  'app_not_reached',
  'monitoring_paused',
  'connecting',
  'demo_unavailable',
];

interface Age {
  kind: 'ok' | 'warn';

  words: string;
}

/** The camera's own age, apart from the status. Null before its first picture. */
function cameraAgeOf(camera: Printer['camera'], isAppReached: boolean, nowMs: number): Age | null {
  const age = ageText(camera.received_at, nowMs);
  const receivedAt = parseInstant(camera.received_at);

  if (age === null || receivedAt === null) {
    return null;
  }

  // Pictures do arrive then, so "No picture" would be wrong.
  if (camera.frozen && isAppReached) {
    return { kind: 'warn', words: 'The same picture keeps coming' };
  }

  // The page hears of new pictures only every few seconds, so 10 s here is no reason to warn yet.
  const isOld = (nowMs - receivedAt) / 1000 > CAMERA_THRESHOLDS.unavailableAfterS;

  return camera.state === 'fresh' && isAppReached && !isOld
    ? { kind: 'ok', words: `Camera from ${age} ago` }
    : { kind: 'warn', words: `No picture for ${age}` };
}

@Component({
  selector: 'app-printer-page',
  imports: [
    ResultReceipt,
    Button,
    CameraPanel,
    EarlierPrints,
    EndedFacts,
    EndedPrintPlace,
    Icon,
    ManualPrints,
    ModelLinkCard,
    MovesFocusOn,
    NextInPlan,
    QuickPrintActions,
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
    headlineFacts(this.page()!, this.state()!, this.data.nowMs()),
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

  protected readonly codeOfFailure = computed(() => {
    const stillReportsIt = this.printer()?.status.value === 'failed' && !this.data.isStatusLost();

    return this.state() === 'failed' && stillReportsIt ? this.page()!.error_code : null;
  });

  protected readonly editing = signal<PrintData | null>(null);
  protected readonly messages = inject(SavedMessages);
  private readonly api = inject(ApiClient);
  protected readonly duration = formatDuration;
  protected readonly grams = printGramsText;
  protected readonly forecast = createResource({
    params: () => ({
      saved: this.messages.lastSaved()?.version,
      revision: this.messages.revision(),
    }),
    load: () => this.api.get('/api/v1/planner/queue/forecast'),
    keepPrevious: true,
  });
  protected readonly nextQueued = computed(() => {
    const queue = this.forecast.data();
    return queue?.rows.find((row) => row.run_id && row.run_id === queue.next_run_id);
  });
  protected readonly scheduled = computed(() => {
    const planned = this.page()?.next_in_plan;
    return !this.forecast.data() || planned?.planned_run_id === this.nextQueued()?.run_id
      ? planned
      : null;
  });

  constructor() {
    keepFresh(this.forecast);
  }

  protected refreshPrints(): void {
    this.data.reload();
    this.forecast.reload();
  }

  private readonly forms = inject(PrintForms);
  private readonly savedHere = signal<{ id: string; revision: number } | null>(null);
  protected readonly saved = computed(() => {
    const receipt = this.savedHere();
    const print = this.messages.lastSaved();
    if (
      !receipt ||
      !print ||
      print.id !== receipt.id ||
      receipt.revision !== this.messages.revision()
    ) {
      return null;
    }
    return {
      print,
      name: printName(print),
      amounts: print.usage_lines.map((line) =>
        line.grams == null
          ? 'Grams unknown'
          : (['manual', 'measured'].includes(line.provenance) ? '' : '≈') +
            printGramsText(line.grams) +
            ' g',
      ),
    };
  });

  protected finished(outcome: ResultFormOutcome): void {
    this.editing.set(null);
    if (outcome.kind === 'saved') {
      this.savedHere.set({ id: outcome.printId, revision: this.messages.revision() });
    }
    this.data.reload();
  }

  protected changeGrams(printId: string, index: number, event: Event): void {
    const focus = { focus: 'grams' as const, focusLine: index };
    void this.forms.open({ use: 'change', printId, ...focus }, event.currentTarget as HTMLElement);
  }

  /** A new headline never replaces the owner's unfinished answers. */
  protected readonly endedPrint = computed(() => {
    const editing = this.editing();
    if (editing) {
      return editing;
    }
    const print = this.page()?.headline;
    const isWaiting = print && print.confirmed_at === null && !print.form_is_folded;

    return this.isEnded() && isWaiting && print.id !== this.saved()?.print.id ? print : null;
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

  protected readonly statusAge = computed<Age | null>(() => {
    const printer = this.printer();

    if (printer?.monitoring_paused) {
      return null;
    }

    const page = this.page();
    const at = page ? statusReceivedAt(page) : null;
    const age = agoText(at, this.data.nowMs());
    const seenAt = parseInstant(at);

    if (seenAt === null || age === null) {
      return null;
    }

    if (this.data.isStatusLost()) {
      const minutes = shownMinutes(Math.max(0, (this.data.nowMs() - seenAt) / 1000));

      return { kind: 'warn', words: `No status for ${minutes} min` };
    }

    return { kind: 'ok', words: `Status from ${age}` };
  });

  protected readonly cameraAge = computed(() => {
    const printer = this.printer();

    if (!printer || printer.monitoring_paused) {
      return null;
    }

    return cameraAgeOf(printer.camera, this.data.isAppReached(), this.data.nowMs());
  });

  protected readonly ages = computed(
    () =>
      [this.statusAge()?.words, this.cameraAge()?.words].filter((part) => !!part).join(', ') ||
      null,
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
    // The findings of the recording come with it (D7), so it has nothing to do with AI.
    const needsAi = !this.printer()?.simulated;
    let unavailable: CameraCheck['unavailable'] = null;

    if (needsAi && detection?.model_state === 'switched_off') {
      unavailable = 'ai_off';
    } else if (detection && !detection.enabled) {
      unavailable = 'detection_off';
    } else if (needsAi && detection?.model_state === 'unreachable') {
      unavailable = 'ai_silent';
    }

    return {
      unavailable,
      possible: found ? { what: found.alert.title, at: found.alert.first_observed_at } : null,
      coverage: null,
      isStatusFresh: !this.data.isStatusLost(),
    };
  }
}
