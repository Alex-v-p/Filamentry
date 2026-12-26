/**
 * The name of the headline's print, the headline with its second line, the progress and the two
 * times. Last known values stand apart with their time; they are never shown as current.
 */
import { Component, computed, inject, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { createResource } from '../../../core/data/resource';
import { ApiClient } from '../../../core/api/api-client';
import { formatDuration } from '../../../core/format/duration';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { printerLinks } from '../printer-links';
import type { LastReadings } from './last-status';
import type { PrinterPageData } from './page-types';
import { HeadlineFacts, finishText } from './print-headline';
import type { HeadlineState } from './print-headline';
import { clockTime, printName, timeLeftText } from './words';

const LAST_STATUS_WORDS: Record<string, string> = {
  idle: 'Idle',
  preparing: 'Preparing',
  printing: 'Printing',
  paused: 'Paused',
  finished: 'Finished',
  failed: 'Failed',
  cancelled: 'Cancelled',
};

const RUNNING_STATES: readonly HeadlineState[] = ['preparing', 'printing', 'paused'];

/** The last status had a print of which the progress and the finish were still to come. */
const RUNNING_STATUSES = ['preparing', 'printing', 'paused'];

@Component({
  selector: 'app-progress-block',
  imports: [DemoMark, RouterLink],
  host: { class: 'col g12' },
  template: `
    <div class="row sp items-end">
      <div>
        @if (print(); as print) {
          <p>
            <a class="link" [routerLink]="links.print(print.id)">{{ name() }}</a>
            <app-demo-mark class="ml-2" [demo]="print.is_demo" />
          </p>
        }

        <p class="display">{{ headline() }}</p>
      </div>

      @if (lastKnown(); as last) {
        <div class="r">
          <p class="s m">Last known, {{ last.at }}</p>
          <p class="b">{{ last.words }}</p>
        </div>
      } @else if (percent() !== null) {
        <div class="r">
          <p class="num">{{ percent() }} %</p>

          @if (timeLeft(); as left) {
            <p class="s m">{{ left }}</p>
          }
        </div>
      }
    </div>

    @if (text(); as text) {
      <p class="m">{{ text }}</p>
    }

    @if (state() === 'paused') {
      <p class="s m">No finish time while paused</p>
    }

    @if (showsMeter()) {
      @if (percent() === null) {
        <div class="meter hatch" role="img" aria-label="Progress unknown"></div>
      } @else {
        <div
          class="meter"
          role="progressbar"
          aria-valuemin="0"
          aria-valuemax="100"
          aria-label="Print progress"
          [attr.aria-valuenow]="percent()"
        >
          <span class="bg-ink" [style.width.%]="percent()"></span>
        </div>
      }
    }

    @if (isLost()) {
      <p class="s m">Progress and finish time come back when the printer answers again.</p>
    } @else if (showsTimes()) {
      @if (!print()?.plate_id) {
        <p class="s m">
          The time comes from the printer. There’s no slicer estimate until you link the print to a
          model.
        </p>
      } @else {
        <dl class="kv s">
          <dt>Printer</dt>
          <dd>{{ printerTime() }}</dd>

          <dt>Slicer</dt>
          <dd>{{ slicerTime() }}</dd>
        </dl>
      }
    }

    @if (ages(); as ages) {
      <p class="s m lg:hidden">{{ ages }}</p>
    }
  `,
})
export class ProgressBlock {
  readonly page = input.required<PrinterPageData>();

  readonly facts = input.required<HeadlineFacts>();

  readonly headline = input.required<string>();

  readonly text = input.required<string | null>();

  /** Shown only where the headline itself says that contact is lost. */
  readonly lastReadings = input.required<LastReadings | null>();

  readonly nowMs = input.required<number>();

  /** "Status from 8 s ago", and the camera's, which a phone shows here. */
  readonly ages = input<string | null>(null);

  private readonly api = inject(ApiClient);

  protected readonly links = printerLinks;

  protected readonly state = computed(() => this.facts().state);

  protected readonly print = computed(() => this.page().headline);

  protected readonly name = computed(() => printName(this.print()!));

  protected readonly isLost = computed(() =>
    ['status_lost', 'app_not_reached', 'no_free_connection'].includes(this.state()),
  );

  protected readonly percent = computed(() => {
    const value = this.page().progress_pct;
    const isRunning = RUNNING_STATES.includes(this.state());

    return value === null || !isRunning ? null : Math.round(value);
  });

  protected readonly showsMeter = computed(
    () =>
      (this.print() !== null && ['printing', 'paused'].includes(this.state())) ||
      this.state() === 'unknown_code' ||
      this.isLost(),
  );

  protected readonly showsTimes = computed(
    () => this.print() !== null && this.state() === 'printing',
  );

  protected readonly timeLeft = computed(() => {
    const remaining = this.page().printer?.remaining_s;

    return this.state() === 'printing' && remaining?.state === 'fresh'
      ? timeLeftText(remaining.value ?? null)
      : null;
  });

  protected readonly lastKnown = computed(() => {
    const last = this.lastReadings();

    if (!this.isLost() || last === null) {
      return null;
    }

    const { status, progressPct, finishAt } = last;
    const wasRunning = status === null || RUNNING_STATUSES.includes(status);
    const parts = [
      status ? LAST_STATUS_WORDS[status] : null,
      progressPct === null || !wasRunning ? null : `${Math.round(progressPct)} %`,
      finishAt === null || !wasRunning ? null : `done about ${finishText(finishAt, this.nowMs())}`,
    ].filter((part) => !!part);

    return parts.length === 0 ? null : { at: clockTime(last.receivedAt), words: parts.join(', ') };
  });

  protected readonly printerTime = computed(() => {
    const finish = this.facts().finishAt;
    const done = finish === null ? null : `done about ${finishText(finish, this.nowMs())}`;

    return [this.timeLeft(), done].filter((part) => part !== null).join(', ') || 'Unknown';
  });

  private readonly plate = createResource({
    params: () => this.print()?.plate_id ?? undefined,
    load: (plateId) =>
      this.api.get('/api/v1/imports/plates/{plate_id}', { path: { plate_id: plateId } }),
  });

  protected readonly slicerTime = computed(() => {
    const plate = this.plate.data();

    if (!plate) {
      return 'Unknown';
    }

    const duration = formatDuration(plate.duration_s);

    if (duration === null) {
      return 'No estimate';
    }

    const age = plate.estimate_stale ? 'an old estimate' : 'estimated';

    return `${duration} for the whole print, ${age}`;
  });
}
