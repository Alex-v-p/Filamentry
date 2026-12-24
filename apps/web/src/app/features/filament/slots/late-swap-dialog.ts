/** "Move Test clip to Black C?": grams of confirmed prints that came off another spool (H33.7). */
import { Component, computed, inject } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { SaveActions } from '../../../core/saves/save-actions';
import { Button } from '../../../shared/ui/button/button';
import { formatGramsAmount } from '../../../shared/ui/numbers/amounts';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { SpoolChanges } from '../forms/spool-changes';
import type { SpoolRef } from '../data/filament-types';
import { onSpoolText, roundedGrams } from '../text/amount-text';
import { isPositive } from '../text/compare-grams';
import type { ConfirmedPrint } from './slot-types';

export interface LateSwapData {
  prints: ConfirmedPrint[];

  toSpool: Pick<SpoolRef, 'id' | 'label'>;

  /** "Black C was in slot 1 since 18:50." */
  since: string;
}

@Component({
  selector: 'app-late-swap-dialog',
  imports: [Button, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      <div class="col g8">
        <p>{{ surface.data.since }}</p>

        @for (line of lines; track $index) {
          <p>{{ line }}</p>
        }

        @for (line of amounts(); track $index) {
          <p>{{ line }}</p>
        }

        @if (planText(); as text) {
          <p>Your plan: {{ text }}</p>
        }
      </div>

      <button appButton surfaceOther (click)="surface.close()">Leave it</button>

      <button appButton surfaceMain kind="primary" (click)="move()">{{ moveWords() }}</button>
    </app-surface-frame>
  `,
})
export class LateSwapDialog {
  protected readonly surface = injectSurface<LateSwapData>();

  private readonly api = inject(ApiClient);

  private readonly saves = inject(SaveActions);

  private readonly changes = inject(SpoolChanges);

  protected readonly lines = this.surface.data.prints.map((print) => {
    const name = print.name ?? 'A print';
    const from = print.from_spool.label;

    return print.grams === null
      ? `How much ${name} used of ${from} is unknown.`
      : `${name} is confirmed with ${formatGramsAmount(print.grams, 'used')} on ${from}.`;
  });

  /** Both spools before and after the move, as the server works it out. */
  private readonly preview = createResource({
    params: () => this.surface.data,
    load: ({ prints, toSpool }) =>
      this.api.get('/api/v1/filament/slots/late-swap/preview', {
        query: {
          to_spool_id: toSpool.id,
          attempt_id: prints.map((print) => print.attempt_id),
          settlement_number: prints.map((print) => print.settlement_number),
          from_spool_id: prints.map((print) => print.from_spool.id),
        },
      }),
  });

  protected readonly amounts = computed(() =>
    (this.preview.data()?.spools ?? []).map(
      ({ spool, before, after }) =>
        `${spool.label} ${onSpoolText(before)} becomes ${onSpoolText(after)}`,
    ),
  );

  /** What the plan of the spool that gets the grams says afterwards. */
  protected readonly planText = computed(() => {
    const { toSpool } = this.surface.data;
    const after = this.preview.data()?.spools.find((one) => one.spool.id === toSpool.id)?.after;

    if (!after || !isPositive(after.reserved_g)) {
      return null;
    }

    if (after.short_g !== null && isPositive(after.short_g)) {
      return `${roundedGrams(after.short_g, 'short')} short on ${toSpool.label}`;
    }

    if (after.free_unknown_until !== null) {
      return null;
    }

    if (after.reserved_misses_waste) {
      return 'Still fits, without colour-change waste. Weigh it after the print.';
    }

    return `Still fits, ${toSpool.label} needs ${roundedGrams(after.reserved_g, 'reserved')}`;
  });

  protected readonly moveWords = computed(() => {
    const { prints, toSpool } = this.surface.data;
    const [only] = prints;
    const grams = prints.length === 1 ? formatGramsAmount(only.grams, 'used') : null;

    return `Move ${grams ?? 'it'} to ${toSpool.label}`;
  });

  protected move(): void {
    const { prints, toSpool } = this.surface.data;
    const names = prints.map((print) => print.name ?? 'A print').join(' and ');
    const doing = `moving ${names} to ${toSpool.label}`;
    const body = {
      to_spool_id: toSpool.id,
      moves: prints.map((print) => ({
        attempt_id: print.attempt_id,
        settlement_number: print.settlement_number,
        from_spool_id: print.from_spool.id,
      })),
    };
    const api = this.api;
    const changes = this.changes;

    this.surface.close();

    void this.saves.run({
      doing,
      notDone: 'The grams aren’t moved.',
      send: (idempotencyKey) =>
        api.post('/api/v1/filament/slots/late-swap', { body, idempotencyKey }),
      done: (result) => {
        changes.changed();

        const [first, ...also] = result?.event_ids ?? [];

        return {
          text: `${names} moved to ${toSpool.label}`,
          undo: first
            ? {
                doing: `undoing the move of ${names}`,
                notDone: 'Couldn’t undo this.',
                send: (idempotencyKey) =>
                  api.post('/api/v1/filament/undo/{event_id}', {
                    path: { event_id: first },
                    body: { also },
                    idempotencyKey,
                  }),
                done: () => changes.changed(),
              }
            : undefined,
        };
      },
    });
  }
}

export function openLateSwapDialog(surfaces: Surfaces, data: LateSwapData): void {
  const names = data.prints.map((print) => print.name ?? 'A print').join(' and ');

  surfaces.open<LateSwapDialog, LateSwapData>(LateSwapDialog, {
    kind: 'dialog',
    title: `Move ${names} to ${data.toSpool.label}?`,
    data,
  });
}
