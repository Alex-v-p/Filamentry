/** "Pin to a place" (boards K26.18 and K50.3). */
import { Component, computed, inject, viewChild } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Button } from '../../../shared/ui/button/button';
import { SurfaceFrame, SurfaceOther, injectSurface } from '../../../shared/ui/surface';
import { OrderPicker, type Place } from '../pickers/order-picker';
import { plateName, type ServerRow } from '../plates/plate-row';

export interface PinData {
  row: ServerRow;
}

/** All rows of the plan; more than this many places nobody has. */
const ALL_ROWS = 200;

/**
 * The places after the last started plate, each named after the plate before it. A place another
 * pin has can't be chosen (D5, "Lists and details").
 */
export function placesOf(rows: readonly ServerRow[], runId: string): Place[] {
  const planned = rows
    .filter((row) => row.place !== null)
    .sort((first, second) => first.place! - second.place!);
  const lastStarted = planned.reduce((last, row, index) => (row.has_started ? index : last), -1);

  return planned.slice(lastStarted + 1).map((row, index) => {
    const before = planned[lastStarted + index];
    const holder = row.is_pinned && row.plate.run_id !== runId ? row : null;

    return {
      place: row.place!,
      label: before ? `${row.place}, after ${plateName(before.plate)}` : `${row.place}, first`,
      taken: holder ? `${plateName(holder.plate)} is pinned here` : null,
    };
  });
}

@Component({
  selector: 'app-planner-pin-dialog',
  imports: [Button, OrderPicker, SurfaceFrame, SurfaceOther],
  template: `
    <app-surface-frame [unsaved]="picker()?.isChanged() ? 'You haven’t saved this choice.' : null">
      @if (rows.data(); as page) {
        <app-order-picker
          doneText="Compare plans"
          [places]="places()"
          [value]="data.row.is_pinned ? data.row.place : null"
          (chosen)="surface.close({ place: $event })"
          (cancelled)="surface.requestClose()"
        />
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

  protected readonly rows = createResource({
    params: () => true,
    load: () => this.api.get('/api/v1/planner/plates', { query: { limit: ALL_ROWS } }),
  });

  protected readonly places = computed(() =>
    placesOf(this.rows.data()?.items ?? [], this.data.row.plate.run_id),
  );
}
