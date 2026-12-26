/** One print (M33, M38). "Change" opens the shared result form. */
import { Component, computed, effect, inject, untracked } from '@angular/core';
import { Router } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Connection } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import {
  formatGramsAmount,
  formatMoney,
  formatPrintTime,
  formatWhen,
} from '../../../shared/ui/numbers';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  SurfaceRef,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { modelLinks } from '../data/model-links';
import type { ModelStore } from '../data/model-store';
import { costText } from './cost-text';
import { filamentOf, historyRows, resultWords } from './history-values';

interface Data {
  store: ModelStore;

  printId: string;
}

@Component({
  selector: 'app-one-print',
  imports: [Button, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      @if (facts(); as facts) {
        <dl class="col g8">
          @for (fact of facts; track fact.name) {
            <div class="flex gap-3">
              <dt class="m w-24 flex-none">{{ fact.name }}</dt>

              <dd class="min-w-0 [overflow-wrap:anywhere] whitespace-pre-line">{{ fact.value }}</dd>
            </div>
          }
        </dl>
      } @else {
        <p class="s m" role="status">Loading</p>
      }

      <button surfaceOther appButton (click)="surface.requestClose()">Close</button>

      <button surfaceMain appButton kind="primary" [unavailable]="isOffline()" (click)="change()">
        Change
      </button>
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

  protected readonly isOffline = this.connection.isOffline;

  /** Only the printer's record knows the cost. */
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

    const { print, revisionLabel } = row;
    const record = this.record.data();
    const cost = record
      ? costText(record, formatMoney)
      : this.record.problem()
        ? 'Didn’t load'
        : 'Loading';

    return [
      { name: 'Result', value: resultWords(print) },
      { name: 'Revision', value: revisionLabel ?? 'Unknown' },
      { name: 'Ended', value: formatWhen(print.finished_at, Date.now())?.full ?? 'Unknown' },
      { name: 'Print time', value: formatPrintTime(print.duration_s) ?? 'Unknown' },
      { name: 'Filament', value: filamentOf(print) ?? 'Unknown' },
      { name: 'Used', value: formatGramsAmount(print.grams, 'used') ?? 'Unknown' },
      { name: 'Cost', value: cost },
      { name: 'Note', value: print.notes ?? 'None' },
    ];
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

  protected change(): void {
    void this.router.navigate([modelLinks.printEdit(this.store.modelId()!, this.printId)]);
  }
}

export function openOnePrint(surfaces: Surfaces, data: Data): SurfaceRef<void> {
  return surfaces.open<OnePrint, Data>(OnePrint, { kind: 'drawer', title: 'Print', data });
}
