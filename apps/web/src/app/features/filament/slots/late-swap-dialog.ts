/** "Move Test clip to Black C?": grams of confirmed prints that came off another spool (H33.7). */
import { Component, computed, inject } from '@angular/core';
import { of } from 'rxjs';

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
import { Toasts } from '../../../shared/ui/toast';
import { planAfterMoveText } from '../forms/plan-words';
import { SpoolChanges } from '../forms/spool-changes';
import type { SpoolRef } from '../data/filament-types';
import { onSpoolText } from '../text/amount-text';
import type { ConfirmedPrint, LateSwapResult } from './slot-types';
import { momentWords } from './slot-words';

export interface LateSwapData {
  prints: ConfirmedPrint[];

  toSpool: Pick<SpoolRef, 'id' | 'label'>;

  /** "Black C was in slot 1 since 18:50." */
  since: string;

  /**
   * The present on the clock of the slots, when each line says when its print started: the spool
   * was in the slot before that one. Null leaves the start out.
   */
  startsSeenAtMs: number | null;
}

/** "Test clip started at 10:00 and is confirmed with 9 g on Black A." */
function lineOf(print: ConfirmedPrint, startsSeenAtMs: number | null): string {
  const name = print.name ?? 'A print';
  const from = print.from_spool.label;

  if (print.grams === null) {
    return `How much ${name} used of ${from} is unknown.`;
  }

  const started =
    startsSeenAtMs === null || print.started_at === null
      ? ''
      : ` started at ${momentWords(print.started_at, startsSeenAtMs)} and`;

  return `${name}${started} is confirmed with ${formatGramsAmount(print.grams, 'used')} on ${from}.`;
}

function namesOf(prints: readonly ConfirmedPrint[]): string {
  return prints.map((print) => print.name ?? 'A print').join(' and ');
}

/**
 * Null when nothing was left out.
 *
 * ASSUMPTION(late-swap-left-out): the sentence is ours, D4 has none. The server doesn't say which
 * of the three it was.
 */
function notMovedText(
  { prints, toSpool }: LateSwapData,
  leftOut: readonly string[],
): string | null {
  const staying = prints.filter((print) => leftOut.includes(print.attempt_id));

  if (!staying.length) {
    return null;
  }

  const arent = staying.length === 1 ? 'isn’t' : 'aren’t';
  const thePrints = staying.length === 1 ? 'the print' : 'the prints';

  return `${namesOf(staying)} ${arent} moved: ${thePrints}, the slot or ${toSpool.label} changed meanwhile.`;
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

        @if (stayingText(); as text) {
          <p>{{ text }}</p>
        }
      </div>

      <button appButton surfaceOther (click)="surface.close()">Leave it</button>

      @if (canMove()) {
        <button appButton surfaceMain kind="primary" (click)="move()">{{ moveWords() }}</button>
      }
    </app-surface-frame>
  `,
})
export class LateSwapDialog {
  protected readonly surface = injectSurface<LateSwapData>();

  private readonly api = inject(ApiClient);

  private readonly saves = inject(SaveActions);

  private readonly toasts = inject(Toasts);

  private readonly changes = inject(SpoolChanges);

  protected readonly lines = this.surface.data.prints.map((print) =>
    lineOf(print, this.surface.data.startsSeenAtMs),
  );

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
          // 0: the line of that print has no slot.
          channel: prints.map((print) => print.channel ?? 0),
        },
      }),
  });

  /** Which print is using the spool that gets the grams. */
  private readonly page = createResource({
    params: () => this.surface.data.toSpool.id,
    load: (id) => this.api.get('/api/v1/filament/spools/{spool_id}', { path: { spool_id: id } }),
  });

  protected readonly amounts = computed(() =>
    (this.preview.data()?.spools ?? []).map(
      ({ spool, before, after }) =>
        `${spool.label} ${onSpoolText(before)} becomes ${onSpoolText(after)}`,
    ),
  );

  /** The prints that the server wouldn't move now. */
  private readonly leftOut = computed(() => this.preview.data()?.left_out ?? []);

  protected readonly stayingText = computed(() => notMovedText(this.surface.data, this.leftOut()));

  /** Not known yet counts as yes: the save has the last word. */
  protected readonly canMove = computed(
    () => this.leftOut().length < this.surface.data.prints.length,
  );

  /** What the plan of the spool that gets the grams says afterwards. */
  protected readonly planText = computed(() => {
    const { toSpool } = this.surface.data;
    const after = this.preview.data()?.spools.find((one) => one.spool.id === toSpool.id)?.after;

    const page = this.page.data();

    return page && after ? planAfterMoveText(page, after) : null;
  });

  protected readonly moveWords = computed(() => {
    const { prints, toSpool } = this.surface.data;
    const [only] = prints;
    const grams = prints.length === 1 ? formatGramsAmount(only.grams, 'used') : null;

    return `Move ${grams ?? 'it'} to ${toSpool.label}`;
  });

  protected move(): void {
    const { data } = this.surface;
    const { prints, toSpool } = data;
    const names = namesOf(prints);
    const doing = `moving ${names} to ${toSpool.label}`;
    const body = {
      to_spool_id: toSpool.id,
      moves: prints.map((print) => ({
        attempt_id: print.attempt_id,
        settlement_number: print.settlement_number,
        from_spool_id: print.from_spool.id,
        channel: print.channel,
      })),
    };
    const api = this.api;
    const changes = this.changes;
    const toasts = this.toasts;

    this.surface.close();

    void this.saves.run({
      doing,
      notDone: 'The grams aren’t moved.',
      send: (idempotencyKey) =>
        api.post('/api/v1/filament/slots/late-swap', { body, idempotencyKey }),
      // Which prints moved is only in the answer.
      readStored: (result) => of(result as unknown as LateSwapResult),
      done: (result) => {
        changes.changed();

        // Nobody knows what moved, so nothing is said about it.
        if (!result) {
          return;
        }

        const [first, ...also] = result.event_ids;
        const moved = prints.filter((print) => result.moved.includes(print.attempt_id));
        const movedText = moved.length ? `${namesOf(moved)} moved to ${toSpool.label}` : null;
        const stayed = notMovedText(data, result.left_out);

        // The grams still stand where they were, so this may not look like a success.
        if (!moved.length && stayed) {
          toasts.error(stayed);

          return;
        }

        return {
          text: [movedText, stayed].filter((text) => text !== null).join('. '),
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
  const names = namesOf(data.prints);

  surfaces.open<LateSwapDialog, LateSwapData>(LateSwapDialog, {
    kind: 'dialog',
    title: `Move ${names} to ${data.toSpool.label}?`,
    data,
    // The save it follows can get its answer long after its drawer closed, over another one.
    waitsForRoom: true,
  });
}
