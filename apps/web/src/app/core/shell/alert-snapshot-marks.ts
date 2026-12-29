import { Injectable, inject, signal } from '@angular/core';
import { of } from 'rxjs';

import { ApiClient } from '../api/api-client';
import { SaveActions } from '../saves/save-actions';
import { ALERT_COUNT } from './shell-sources';

/** The list and the bell mark the same snapshot, regardless of how many rows are rendered. */
@Injectable({ providedIn: 'root' })
export class AlertSnapshotMarks {
  private readonly api = inject(ApiClient);
  private readonly saves = inject(SaveActions);
  private readonly alertCount = inject(ALERT_COUNT);

  private readonly active = signal(false);
  readonly saving = this.active.asReadonly();

  mark(asOf: string, origin: HTMLElement, refresh: () => void): void {
    if (this.active()) {
      return;
    }

    this.active.set(true);

    const changeSettled = () => {
      refresh();
      this.alertCount.refresh?.();
    };

    void this.saves
      .run({
        doing: 'marking the alerts as seen',
        notDone: 'The alerts aren’t marked as seen.',
        about: origin,
        send: (idempotencyKey) =>
          this.api.post('/api/v1/alerts/seen', { body: { as_of: asOf }, idempotencyKey }),
        readStored: (result) =>
          of(typeof result?.['changed'] === 'number' ? { changed: result['changed'] } : null),
        done: (result) => {
          changeSettled();

          const count = result?.changed;
          return {
            text:
              count === undefined
                ? 'Alerts marked as seen'
                : `${count} ${count === 1 ? 'alert' : 'alerts'} marked as seen`,
          };
        },
      })
      .finally(() => this.active.set(false));
  }
}
