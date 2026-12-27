/** "Pin to a place" (boards K26.18 and K50.3). */
import { Component, computed, effect, inject, signal, viewChild } from '@angular/core';
import { of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Button } from '../../../shared/ui/button/button';
import { SurfaceFrame, SurfaceOther, injectSurface } from '../../../shared/ui/surface';
import { NO_WISHES, pinOf, type DraftWishes } from '../menus/draft-wishes';
import type { DraftChange } from '../messages/draft-changes';
import { OrderPicker, type Place } from '../pickers/order-picker';
import { plateName, type ServerRow } from '../plates/plate-row';
import { createDraftPreview } from './draft-preview';
import { PreviewLines } from './preview-lines';

export interface PinData {
  row: ServerRow;
  wishes?: DraftWishes;
  /** The rows of a proposal; without them the accepted plan is read. */
  rows?: ServerRow[];
}

/** All rows of the plan; more than this many places nobody has. */
const ALL_ROWS = 200;

/**
 * The places after the last started plate, each named after the plate before it. A place another
 * pin has can't be chosen (D5, "Lists and details").
 */
export function placesOf(
  rows: readonly ServerRow[],
  runId: string,
  wishes: DraftWishes = NO_WISHES,
): Place[] {
  const planned = rows
    .filter((row) => row.place !== null)
    .sort((first, second) => first.place! - second.place!);
  const lastStarted = planned.reduce((last, row, index) => (row.has_started ? index : last), -1);

  return planned.slice(lastStarted + 1).map((row, index) => {
    const before = planned[lastStarted + index];
    const holder = planned.find(
      (other) => other.plate.run_id !== runId && pinOf(other, wishes) === row.place,
    );

    return {
      place: row.place!,
      label: before ? `${row.place}, after ${plateName(before.plate)}` : `${row.place}, first`,
      taken: holder ? `${plateName(holder.plate)} is pinned here` : null,
    };
  });
}

@Component({
  selector: 'app-planner-pin-dialog',
  imports: [Button, OrderPicker, PreviewLines, SurfaceFrame, SurfaceOther],
  template: `
    <app-surface-frame [unsaved]="picker()?.isChanged() ? 'You haven’t saved this choice.' : null">
      @if (rows.data(); as page) {
        <app-order-picker
          doneText="Compare plans"
          [places]="places()"
          [value]="pinned"
          (chosen)="done($event)"
          (cancelled)="surface.requestClose()"
        />

        <app-planner-preview-lines [preview]="preview" notSaved="The pin wasn’t saved." />
      } @else if (rows.status() === 'failed') {
        <p role="alert">The places didn’t load.</p>
      } @else {
        <p class="m" role="status">Loading the places</p>
      }

      @if (rows.status() === 'failed') {
        <button appButton surfaceOther (click)="rows.reload()">Try again</button>
      }
    </app-surface-frame>
  `,
})
export class PinDialog {
  protected readonly surface = injectSurface<PinData, { place: number | null }>();

  private readonly api = inject(ApiClient);

  protected readonly data = this.surface.data;

  protected readonly picker = viewChild(OrderPicker);

  protected readonly pinned = pinOf(this.data.row, this.data.wishes ?? NO_WISHES);

  protected readonly rows = createResource({
    params: () => true,
    load: () =>
      this.data.rows
        ? of({ items: this.data.rows })
        : this.api.get('/api/v1/planner/plates', { query: { limit: ALL_ROWS } }),
  });

  protected readonly places = computed(() =>
    placesOf(this.rows.data()?.items ?? [], this.data.row.plate.run_id, this.data.wishes),
  );

  protected readonly preview = createDraftPreview(() => this.changes());

  /** The place that was asked for while its preview was still on its way. */
  private readonly asked = signal<{ place: number | null } | null>(null);

  constructor() {
    effect(() => {
      const asked = this.asked();

      if (asked && !this.preview.isBusy()) {
        this.asked.set(null);
        this.finish(asked.place);
      }
    });
  }

  protected done(place: number | null): void {
    if (this.preview.isBusy()) {
      this.asked.set({ place });
    } else {
      this.finish(place);
    }
  }

  /** A pin that breaks a must rule isn't saved (K27.2). Taking one away always is. */
  private finish(place: number | null): void {
    if (place === null || !this.preview.noPlan()) {
      this.surface.close({ place });
    }
  }

  private changes(): DraftChange[] {
    const picker = this.picker();

    if (!picker?.isChanged()) {
      return [];
    }

    const place = picker.pick() || null;

    return [{ kind: 'pin', run_id: this.data.row.plate.run_id, place }];
  }
}
