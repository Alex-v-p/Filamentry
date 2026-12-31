import { Component, effect, inject, untracked } from '@angular/core';
import { map, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { SaveActions } from '../../../core/saves/save-actions';
import { Connection } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import { Icon } from '../../../shared/ui/icon/icon';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { MovesFocusOn, Surfaces } from '../../../shared/ui/surface';
import { DatesView, rowText, rowTitle, shortRange } from './date-words';
import { DatesChanges } from './dates-changes';
import { openDatesDialog } from './dates-dialog';
import { PlanEffect } from './plan-effect';
import { PlanningRecord } from './planning-record';

/** "I'm away, or home at other times". Dates save from their dialog, outside the save bar. */
@Component({
  selector: 'app-dates-section',
  imports: [Button, DemoMark, Icon, MovesFocusOn],
  template: `
    <div class="col">
      <div class="row sp pb-2">
        <h3 class="t3">I’m away, or home at other times</h3>

        <button
          appButton
          small
          [unavailable]="connection.isOffline()"
          (click)="openDialog(null, $event)"
        >
          <app-icon name="plus" />
          Add dates
        </button>
      </div>

      @if (dates.data(); as rows) {
        @for (row of rows; track row.id) {
          <div class="row g12 wrap border-t border-line py-3.5">
            <app-icon name="plan" />

            <div class="grow">
              <p class="b">
                {{ titleOf(row) }}

                <app-demo-mark [demo]="row.is_demo" />
              </p>

              <p class="s m">{{ textOf(row) }}</p>
            </div>

            <button
              appButton
              small
              kind="quiet"
              [attr.aria-label]="'Change ' + rangeOf(row)"
              [unavailable]="connection.isOffline()"
              (click)="openDialog(row, $event)"
            >
              Change
            </button>

            <button
              appButton
              icon
              kind="quiet"
              [attr.aria-label]="'Remove ' + rangeOf(row)"
              [unavailable]="connection.isOffline()"
              (click)="remove(row)"
            >
              <app-icon name="x" />
            </button>
          </div>
        } @empty {
          <p class="s m">Nothing planned. Add a weekend away and plans work around it.</p>
        }
      } @else if (dates.status() === 'failed') {
        <p class="s m" role="alert">Your dates didn’t load.</p>

        <button appButton small class="self-start" appMovesFocusOn (click)="dates.reload()">
          Try again
        </button>
      }
    </div>
  `,
  host: { class: 'block' },
})
export class DatesSection {
  private readonly api = inject(ApiClient);

  private readonly surfaces = inject(Surfaces);

  private readonly saves = inject(SaveActions);

  private readonly record = inject(PlanningRecord);

  private readonly planEffect = inject(PlanEffect);

  private readonly changes = inject(DatesChanges);

  protected readonly connection = inject(Connection);

  protected readonly textOf = rowText;

  protected readonly dates = createResource<string, DatesView[]>({
    params: () => 'dates',
    load: () =>
      this.api
        .get('/api/v1/planner/dates', { query: { limit: 100 } })
        .pipe(map((page) => page.items)),
  });

  constructor() {
    const countAtStart = this.changes.count();

    effect(() => {
      if (this.changes.count() !== countAtStart) {
        untracked(() => {
          this.reload();
          this.askAboutPlan();
        });
      }
    });
  }

  protected titleOf(row: DatesView): string {
    return rowTitle(row, this.record.view().today);
  }

  protected rangeOf(row: DatesView): string {
    return shortRange(row.first_day, row.last_day);
  }

  protected openDialog(dates: DatesView | null, event: Event): void {
    const data = { dates, today: this.record.view().today };

    openDatesDialog(this.surfaces, data, event.currentTarget as HTMLElement);
  }

  /** No question first, because it can be undone (F17.11). */
  protected remove(row: DatesView): void {
    const range = this.rangeOf(row);

    void this.saves.run<{ event_id: string }>({
      doing: `removing ${range}`,
      subject: row.id,
      notDone: `${range} isn’t removed.`,
      send: (idempotencyKey) =>
        this.api.delete('/api/v1/planner/dates/{date_id}', {
          path: { date_id: row.id },
          idempotencyKey,
        }),
      readStored: (result) => of(result as unknown as { event_id: string }),
      done: (removed) => {
        this.reload();

        const eventId = removed?.event_id;

        return {
          text: `${range} removed`,
          ...(eventId && {
            undo: {
              doing: `putting back ${range}`,
              subject: row.id,
              notDone: 'Couldn’t undo this.',
              send: (idempotencyKey: string) =>
                this.api.post('/api/v1/planner/undo/{event_id}', {
                  path: { event_id: eventId },
                  idempotencyKey,
                }),
              done: () => this.reload(),
            },
          }),
        };
      },
    });
  }

  /** New dates can fall on a moment at which the accepted plan needs you (F17.12). */
  private askAboutPlan(): void {
    this.record.read().subscribe({
      next: (view) => void this.planEffect.tell(view),
      // The dates are saved; the page reads the record again by itself.
      error: () => undefined,
    });
  }

  private reload(): void {
    this.dates.reload();
  }
}
