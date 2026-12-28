/** One print (M33, M38). "Change print result" opens the shared result form. */
import { Component, computed, effect, inject, untracked } from '@angular/core';
import { Router } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Connection } from '../../../core/shell/connection';
import { PrintPhoto } from '../../../shared/prints/print-photo';
import { Button } from '../../../shared/ui/button/button';
import { DemoMark, formatPrintTime, formatWhen } from '../../../shared/ui/numbers';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  SurfaceRef,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { printCostText } from '../../../shared/prints/print-cost';
import { modelLinks } from '../data/model-links';
import type { ModelStore } from '../data/model-store';
import { filamentOf, historyRows, resultWords, revisionLabels, usedText } from './history-values';
import { PrintActions, canRemove } from './print-actions';

interface Data {
  store: ModelStore;

  printId: string;
}

@Component({
  selector: 'app-one-print',
  imports: [Button, DemoMark, PrintPhoto, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      @if (facts(); as facts) {
        <app-demo-mark class="mb-2" [demo]="row()?.print?.simulated ?? false" />

        <dl class="col g8">
          @for (fact of facts; track fact.name) {
            <div class="flex gap-3">
              <dt class="m w-24 flex-none">{{ fact.name }}</dt>

              <dd class="min-w-0 [overflow-wrap:anywhere] whitespace-pre-line">{{ fact.value }}</dd>
            </div>
          }
        </dl>

        @if (photoAttempt(); as attempt) {
          <app-print-photo
            class="mt-4 block"
            [attemptId]="attempt.id"
            [version]="attempt.version"
          />
        }

        @if (mayRemove()) {
          <button
            appButton
            small
            kind="quiet"
            class="mt-4"
            [unavailable]="isOffline()"
            (click)="remove($event.currentTarget)"
          >
            Remove from history
          </button>
        }
      } @else if (hasFailed()) {
        <p class="m" role="alert">The print didn’t load.</p>

        <button appButton small (click)="loadAgain()">Try again</button>
      } @else {
        <p class="s m" role="status">Loading</p>
      }

      <button surfaceOther appButton (click)="surface.requestClose()">Close</button>

      @if (facts()) {
        <button
          surfaceMain
          appButton
          kind="primary"
          [unavailable]="isOffline()"
          (click)="change($event.currentTarget)"
        >
          {{ isUnconfirmed() ? 'Confirm print' : 'Change print result' }}
        </button>
      }
    </app-surface-frame>
  `,
})
class OnePrint {
  protected readonly surface = injectSurface<Data>();

  private readonly store = this.surface.data.store;

  private readonly printId = this.surface.data.printId;

  private readonly api = inject(ApiClient);

  private readonly router = inject(Router);

  private readonly toasts = inject(Toasts);

  private readonly connection = inject(Connection);

  private readonly actions = inject(PrintActions);

  protected readonly isOffline = this.connection.isOffline;

  /** The printer's record has the current booked usage and cost. */
  private readonly record = createResource({
    params: () => this.printId,
    load: (id) => this.api.get('/api/v1/printer/prints/{attempt_id}', { path: { attempt_id: id } }),
  });

  private readonly row = computed(() => {
    const detail = this.store.detail.data();

    return detail ? historyRows(detail).find((one) => one.print.attempt_id === this.printId) : null;
  });

  protected readonly facts = computed(() => {
    const row = this.row();

    if (!row) {
      return null;
    }

    const { print, revisions } = row;
    const record = this.record.data();
    const cost = record
      ? printCostText(record.cost_exact, record.cost_is_minimum)
      : this.record.problem()
        ? 'Didn’t load'
        : 'Loading';

    return [
      { name: 'Result', value: resultWords(print) },
      { name: 'Revision', value: revisionLabels(revisions).join(' and ') || 'Unknown' },
      { name: 'Ended', value: formatWhen(print.finished_at, Date.now())?.full ?? 'Unknown' },
      { name: 'Print time', value: formatPrintTime(print.duration_s) ?? 'Unknown' },
      { name: 'Filament', value: filamentOf(print) ?? 'Unknown' },
      {
        name: 'Used',
        value: usedText(
          print.grams,
          record?.attempt.usage_confirmed ? record.attempt.usage_lines : [],
        ),
      },
      { name: 'Cost', value: cost },
      { name: 'Note', value: print.notes ?? 'None' },
    ];
  });

  protected readonly hasFailed = computed(
    () => !this.store.detail.data() && this.store.detail.problem() !== null,
  );

  protected readonly isUnconfirmed = computed(() => this.row()?.print.outcome === 'unknown');

  protected readonly photoAttempt = computed(() => {
    const attempt = this.record.data()?.attempt;

    return attempt?.has_photo ? attempt : null;
  });

  protected readonly mayRemove = computed(() => {
    const record = this.record.data();

    return record ? canRemove(record.attempt) : false;
  });

  constructor() {
    effect(() => {
      // Loaded and not there: the print is gone, or it was never this model's.
      if (this.row() === undefined) {
        untracked(() => {
          this.toasts.success('That print isn’t there any more');
          this.surface.close();
        });
      }
    });
  }

  protected loadAgain(): void {
    this.store.detail.reload();
  }

  protected change(origin: EventTarget | null): void {
    if (this.isUnconfirmed()) {
      void this.actions.confirm(this.store, this.printId, origin as HTMLElement);
      return;
    }

    void this.router.navigate([modelLinks.printEdit(this.store.modelId()!, this.printId)]);
  }

  protected remove(origin: EventTarget | null): void {
    void this.actions.remove(this.store, this.row()!, origin as HTMLElement);
  }
}

export function openOnePrint(surfaces: Surfaces, data: Data): SurfaceRef<void> {
  return surfaces.open<OnePrint, Data>(OnePrint, { kind: 'drawer', title: 'Print', data });
}
