/**
 * "Add the pictures to my trial" and "Use in a trial": into the owner's own trial, or into a new
 * one that the trial page then shows. The server says why it can't (docs/design/D7.md, C44).
 */
import { Injectable, inject } from '@angular/core';
import { Router } from '@angular/router';
import { Observable, firstValueFrom, from } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { ApiProblem } from '../../../core/api/problem';
import { randomId } from '../../../core/api/random-id';
import { SaveActions } from '../../../core/saves/save-actions';
import { detectionLinks } from './detection-links';

type Schemas = components['schemas'];

export type TrialSource = { alertId: string } | { savedPrintId: string };

/** The demo's pictures never go into a trial of the owner's own (I309). */
export const DEMO_PICTURES_REASON =
  'These are demo pictures. A trial of your own needs pictures from your own printer.';

const TRIAL_BLOCK_WORDS: Partial<Record<Schemas['TrialBlock'], string>> = {
  trial_runs: 'Wait until the trial is ready, or cancel it.',
};

export function ownTrial(page: Schemas['TrialPage']): Schemas['TrialView'] | null {
  return [page.new, page.with_result].find((trial) => trial?.kind === 'own') ?? null;
}

export function addedWords(added: number): string {
  if (added === 0) {
    return 'These pictures are in your trial already';
  }

  return `${added} picture${added === 1 ? '' : 's'} added to your trial`;
}

@Injectable({ providedIn: 'root' })
export class TrialAdd {
  private readonly api = inject(ApiClient);

  private readonly saves = inject(SaveActions);

  private readonly router = inject(Router);

  /** `done` runs once the pictures are in, so that the page can read again. */
  add(source: TrialSource, done: () => void = () => {}): void {
    let trialId: string | null = null;
    let isNewTrial = false;
    // Its own key: a second try of this action starts no second trial.
    const startKey = randomId();

    void this.saves.run<Schemas['AddedPictures']>({
      doing: 'adding pictures to your trial',
      notDone: 'The pictures aren’t added.',
      send: (key) =>
        from(
          (async () => {
            if (trialId === null) {
              const trial = ownTrial(await firstValueFrom(this.api.get('/api/v1/ai/trial')));
              const blockedBy = trial?.change_blocked_by;

              if (blockedBy && TRIAL_BLOCK_WORDS[blockedBy]) {
                throw new ApiProblem({
                  kind: 'problem',
                  status: 409,
                  code: blockedBy,
                  detail: TRIAL_BLOCK_WORDS[blockedBy],
                  isAboutKey: true,
                });
              }

              isNewTrial = trial === null;
              trialId = trial?.id ?? (await this.startTrial(startKey));
            }

            return firstValueFrom(this.send(trialId, source, key));
          })(),
        ),
      done: (result) => {
        done();

        if (isNewTrial) {
          void this.router.navigateByUrl(detectionLinks.trial);

          return;
        }

        const ids = result?.picture_ids ?? [];
        const trial = trialId!;

        return {
          text: result ? addedWords(result.added) : 'The pictures are in your trial',
          undo: ids.length
            ? {
                doing: 'taking the pictures out of your trial',
                notDone: 'Couldn’t undo this.',
                send: (key: string) =>
                  this.api.post('/api/v1/ai/trial/{trial_id}/pictures/delete', {
                    path: { trial_id: trial },
                    body: { picture_ids: ids },
                    idempotencyKey: key,
                  }),
                done: () => done(),
              }
            : undefined,
        };
      },
    });
  }

  private async startTrial(key: string): Promise<string> {
    const page = await firstValueFrom(
      this.api.post('/api/v1/ai/trial', { body: { kind: 'own' }, idempotencyKey: key }),
    );

    return ownTrial(page)!.id;
  }

  private send(
    trialId: string,
    source: TrialSource,
    key: string,
  ): Observable<Schemas['AddedPictures']> {
    const path = { trial_id: trialId };

    return 'alertId' in source
      ? this.api.post('/api/v1/ai/trial/{trial_id}/pictures/from-alert', {
          path,
          body: { alert_id: source.alertId },
          idempotencyKey: key,
        })
      : this.api.post('/api/v1/ai/trial/{trial_id}/pictures/from-saved-print', {
          path,
          body: { saved_print_id: source.savedPrintId },
          idempotencyKey: key,
        });
  }
}
