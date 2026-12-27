/** Everything the Alerts pages save. None of it changes a print, a spool, a plan or the printer. */
import { Injectable, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { SessionCache } from '../../../core/data/session-cache';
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

export type Answer = 'confirmed' | 'dismissed' | null;

const ANSWER_WORDS = {
  confirmed: 'You said you saw it too',
  dismissed: 'You said it looks fine',
  none: 'Your answer is taken back',
};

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

  private readonly answering = signal<ReadonlySet<string>>(new Set());

  private readonly answerNumbers = new Map<string, number>();

  /** Rises after every change: an open page reads again. */
  readonly revision = this.revisionSignal.asReadonly();

  constructor() {
    // A save that is let go of at sign-out never ends.
    inject(SessionCache).register(() => this.answering.set(new Set()));
  }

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

        const count = result?.changed ?? shown.length;
        const eventId = result?.event_id;

        return {
          text: `${count === 1 ? '1 alert' : `${count} alerts`} marked as ${state}`,
          // The entry in the history knows which alerts this changed; nothing else is flipped.
          undo: eventId
            ? {
                doing: `undoing the marking of ${words}`,
                notDone: 'Couldn’t undo this.',
                send: (idempotencyKey: string) =>
                  this.api.post('/api/v1/activity/{event_id}/undo', {
                    path: { event_id: eventId },
                    idempotencyKey,
                  }),
                done: () => this.changed(),
              }
            : undefined,
        };
      },
    });
  }

  /** An answer of this alert has no result yet: its buttons wait. */
  isAnswering(alertId: string): boolean {
    return this.answering().has(alertId);
  }

  /**
   * One answer at a time per alert, so that an older one never replaces a newer one. `previous` is
   * what Undo gives back.
   */
  answer(alertId: string, value: Answer, previous: Answer, done: () => void): void {
    if (this.isAnswering(alertId)) {
      return;
    }

    const number = (this.answerNumbers.get(alertId) ?? 0) + 1;
    const isNewest = () => this.answerNumbers.get(alertId) === number;
    const subject = `answer ${alertId}`;

    this.answerNumbers.set(alertId, number);
    // The error of an older answer goes, with its "Try again".
    this.toasts.worked(subject);
    this.setAnswering(alertId, true);

    void this.saves.run({
      doing: 'saving your answer',
      notDone: 'Your answer isn’t saved.',
      subject,
      send: (idempotencyKey) =>
        this.api.post('/api/v1/alerts/{alert_id}/answer', {
          path: { alert_id: alertId },
          body: { answer: value },
          idempotencyKey,
        }),
      done: () => {
        this.setAnswering(alertId, false);
        this.changed();
        done();
        this.toasts.success(ANSWER_WORDS[value ?? 'none'], {
          action: {
            label: 'Undo',
            run: () => {
              if (isNewest()) {
                this.answer(alertId, previous, value, done);
              } else {
                this.toasts.error('Couldn’t undo this. You answered again since.');
              }
            },
          },
        });
      },
      refused: () => this.setAnswering(alertId, false),
      refusedAction: {
        label: 'Try again',
        run: () => {
          if (isNewest()) {
            this.answer(alertId, value, previous, done);
          }
        },
      },
    });
  }

  private setAnswering(alertId: string, isAnswering: boolean): void {
    this.answering.update((ids) => {
      const next = new Set(ids);

      if (isAnswering) {
        next.add(alertId);
      } else {
        next.delete(alertId);
      }

      return next;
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
