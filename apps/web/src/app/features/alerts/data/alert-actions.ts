/** Everything the Alerts pages save. None of it changes a print, a spool, a plan or the printer. */
import { Injectable, inject, signal } from '@angular/core';
import { firstValueFrom, map } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { ApiProblem } from '../../../core/api/problem';
import { SaveActions } from '../../../core/saves/save-actions';
import { ALERT_COUNT } from '../../../core/shell/shell-sources';
import { Surfaces, confirmDelete } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import type { KindChoiceView } from './alert-types';

/** An alert as the page showed it. With more periods by now the server leaves it alone. */
export interface Shown {
  id: string;
  periods: number;
}

/** The most that one request for the list answers. */
export const MOST_ROWS = 200;

@Injectable({ providedIn: 'root' })
export class AlertActions {
  private readonly api = inject(ApiClient);

  private readonly saves = inject(SaveActions);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  private readonly alertCount = inject(ALERT_COUNT);

  private readonly revisionSignal = signal(0);

  /** Rises after every change: an open page reads again. */
  readonly revision = this.revisionSignal.asReadonly();

  changed(): void {
    this.revisionSignal.update((revision) => revision + 1);
    this.alertCount.refresh?.();
  }

  mark(items: readonly Shown[], seen: boolean, about?: HTMLElement): void {
    if (!items.length) {
      return;
    }

    const words = items.length === 1 ? '1 alert' : `${items.length} alerts`;
    const state = seen ? 'seen' : 'new';
    // Only the two fields of the request, also when whole rows are passed in.
    const shown = items.map(({ id, periods }) => ({ id, periods }));
    const body = { items: shown, seen };

    void this.saves.run({
      doing: `marking ${words} as ${state}`,
      notDone: `Not marked as ${state}.`,
      about,
      send: (idempotencyKey) => this.api.post('/api/v1/alerts/marks', { body, idempotencyKey }),
      done: (result) => {
        this.changed();

        const leftAlone = new Set(result?.left_alone ?? []);
        const marked = shown.filter((item) => !leftAlone.has(item.id));
        const count = result?.changed ?? marked.length;

        return {
          text: `${count === 1 ? '1 alert' : `${count} alerts`} marked as ${state}`,
          undo: {
            doing: `marking ${words} as ${seen ? 'new' : 'seen'}`,
            notDone: 'Couldn’t undo this.',
            send: (idempotencyKey: string) =>
              this.api.post('/api/v1/alerts/marks', {
                body: { items: marked, seen: !seen },
                idempotencyKey,
              }),
            done: () => this.changed(),
          },
        };
      },
    });
  }

  /**
   * Every new alert of any age. The normal view holds them all, so it is read in full first; a
   * muted failure isn't in it and stays as it is.
   */
  async markAllSeen(about?: HTMLElement): Promise<void> {
    const newOnes = this.api
      .get('/api/v1/inbox', { query: { limit: MOST_ROWS, offset: 0 } })
      .pipe(map(({ items }) => items.filter((row) => row.is_new)));

    try {
      this.mark(await firstValueFrom(newOnes), true, about);
    } catch (error) {
      this.toasts.error(`Not marked as seen. ${ApiProblem.from(error).detail}`, {
        action: { label: 'Try again', run: () => this.markAllSeen() },
      });
    }
  }

  answer(alertId: string, value: 'confirmed' | 'dismissed' | null, done: () => void): void {
    void this.saves.run({
      doing: 'saving your answer',
      notDone: 'Your answer isn’t saved.',
      subject: `answer ${alertId}`,
      send: (idempotencyKey) =>
        this.api.post('/api/v1/alerts/{alert_id}/answer', {
          path: { alert_id: alertId },
          body: { answer: value },
          idempotencyKey,
        }),
      done: () => {
        this.changed();
        done();
      },
    });
  }

  /** Turns a muted kind on again. Muting asks for how long first, in its own dialog. */
  unmute(kind: KindChoiceView, name: string): void {
    void this.saves.run({
      doing: `turning on “${name}”`,
      notDone: `“${name}” is still muted.`,
      send: (idempotencyKey) =>
        this.api.put('/api/v1/alerts/kinds/{kind}', {
          path: { kind: kind.kind },
          body: { muted: false, version: kind.version },
          idempotencyKey,
        }),
      done: () => {
        this.changed();

        return { text: `“${name}” is on again` };
      },
      refused: () => this.changed(),
    });
  }

  /** For good; the alert, its times and your answer stay. */
  deletePictures(alertId: string, count: number, inTrial: number, origin?: HTMLElement): void {
    const stays = inTrial
      ? ` ${inTrial} of them ${inTrial === 1 ? 'is' : 'are'} in your trial and stay there.`
      : '';

    confirmDelete(this.surfaces, {
      title: count === 1 ? 'Delete this picture?' : `Delete these ${count} pictures?`,
      names: [],
      consequence: `The alert and its times stay. This can’t be undone.${stays}`,
      keep: 'Keep',
      delete: count === 1 ? 'Delete picture' : 'Delete pictures',
      origin,
      run: (idempotencyKey) =>
        firstValueFrom(
          this.api.post('/api/v1/alerts/{alert_id}/pictures/delete', {
            path: { alert_id: alertId },
            idempotencyKey,
          }),
        ).then((result) => {
          this.changed();

          return result;
        }),
      deletedLater: () => this.changed(),
    });
  }
}
