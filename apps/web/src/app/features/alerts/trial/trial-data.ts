import { DestroyRef, Injectable, computed, effect, inject, signal, untracked } from '@angular/core';
import { Router } from '@angular/router';
import { catchError, map, of, switchMap, throwError } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { ApiProblem } from '../../../core/api/problem';
import { keepFresh } from '../../../core/data/freshness';
import { createResource } from '../../../core/data/resource';
import { SessionCache } from '../../../core/data/session-cache';
import { SaveAction, SaveActions } from '../../../core/saves/save-actions';
import { Surfaces, confirmDelete } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { alertLinks } from '../data/alert-links';
import { Question, TrialQuestion } from './trial-question';
import { Label, Picture, TRIAL, Trial, pictures, trialWords } from './trial-words';

/** The run outlives the page that asked for it. Keep following it until it ends or stops. */
@Injectable({ providedIn: 'root' })
export class TrialData {
  private readonly api = inject(ApiClient);

  private readonly saves = inject(SaveActions);

  private readonly router = inject(Router);

  private readonly toasts = inject(Toasts);

  private readonly surfaces = inject(Surfaces);

  private readonly watching = signal<string | null>(null);

  private readonly readers = signal(0);

  readonly saving = signal(false);

  readonly revision = signal(0);

  readonly page = createResource({
    params: () => (this.readers() || this.watching() ? true : undefined),
    load: () => this.api.get('/api/v1/ai/trial'),
  });

  readonly result = computed(() => this.page.data()?.with_result);

  constructor() {
    inject(SessionCache).register(() => {
      this.watching.set(null);
      this.saving.set(false);
    });

    effect(() => {
      const page = this.page.data();

      if (!page) {
        return;
      }

      const running = [page.new, page.with_result].find((item) => item?.state === 'running');
      const previous = untracked(this.watching);

      this.watching.set(running?.current_run?.id ?? null);

      if (previous && page.with_result?.result?.run.id === previous) {
        if (this.router.url.split('?')[0] === TRIAL) {
          const query = this.router.parseUrl(this.router.url).queryParams;

          if (query['new'] === '1') {
            void this.router.navigate([TRIAL], {
              queryParams: { sensitivity: query['sensitivity'] },
              replaceUrl: true,
            });
          }
        } else {
          this.toasts.success('The detection trial is ready', {
            action: { label: 'Show', run: () => this.router.navigate([TRIAL]) },
          });
        }
      }
    });

    effect((cleanup) => {
      if (this.watching()) {
        const timer = setInterval(() => {
          if (!this.page.busy()) {
            this.page.reload();
          }
        }, 5000);

        cleanup(() => clearInterval(timer));
      }
    });
  }

  enter(): void {
    this.readers.update((count) => count + 1);
    inject(DestroyRef).onDestroy(() => this.readers.update((count) => count - 1));
    keepFresh(this.page);
  }

  changed(): void {
    this.revision.update((value) => value + 1);
    this.page.reload();
  }

  ask(title: string, data: Question): Promise<true | undefined> {
    return this.surfaces.open<TrialQuestion, Question, true>(TrialQuestion, {
      kind: 'dialog',
      title,
      data,
    }).closed;
  }

  save<T>(action: SaveAction<T>): void {
    if (this.saving()) {
      return;
    }

    this.saving.set(true);

    void this.saves.run({
      ...action,
      done: (value) => {
        this.saving.set(false);

        return action.done(value);
      },
      refused: (problem) => {
        this.saving.set(false);
        action.refused?.(problem);
      },
      refusedAction: action.refusedAction ?? {
        label: 'Try again',
        run: () => this.save(action),
      },
    });
  }

  prepare(kind: Trial['kind'], done?: (trial: Trial) => void, refused?: () => void): void {
    const setPage = this.page.setter();

    this.save({
      doing: 'preparing the trial',
      notDone: 'Couldn’t prepare the trial.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/ai/trial', { body: { kind }, idempotencyKey }),
      readStored: () => this.api.get('/api/v1/ai/trial'),
      refused,
      done: (page) => {
        if (page?.new?.kind === kind) {
          setPage(page);
          done?.(page.new);
        } else {
          this.page.reload();
        }
      },
    });
  }

  async run(trial: Trial, action: 'start' | 'continue' | 'cancel' = 'start'): Promise<void> {
    const cancel = action === 'cancel';

    if (this.saving() || (!cancel && trial.run_blocked_by)) {
      return;
    }

    if (cancel) {
      const confirmed = await this.ask('Cancel this run?', {
        text: 'Nothing from this run will be kept. Your pictures and labels stay.',
        yes: 'Cancel this run',
        no: 'Keep going',
      });

      if (!confirmed) {
        return;
      }
    } else if (action === 'start' && trial.result) {
      const words = trialWords(trial);
      const what = trial.kind === 'sample' ? 'sample pictures' : 'labelled pictures';
      const count = trial.counts.labelled;
      const confirmed = await this.ask(words.example ? 'Run it with your model?' : 'Run again?', {
        text:
          `Your model will check ${count} ${what}. The new result replaces this one when it’s ready.` +
          (words.estimate ? ` ${words.estimate}` : ''),
        yes: words.example ? 'Run it with your model' : 'Run again',
        no: 'Not now',
      });

      if (!confirmed) {
        return;
      }
    }

    const path = { trial_id: trial.id };
    const doing = { start: 'starting', continue: 'continuing', cancel: 'cancelling' }[action];

    this.save({
      doing: `${doing} the trial`,
      notDone: `Couldn’t ${action} the trial.`,
      send: (idempotencyKey) => {
        const options = { path, idempotencyKey };

        if (action === 'continue') {
          return this.api.post('/api/v1/ai/trial/{trial_id}/run/continue', options);
        }

        if (cancel) {
          return this.checkTrial(
            trial,
            (latest) => !!latest.current_run && latest.current_run.id === trial.current_run?.id,
            'The open run changed. Review it before cancelling.',
          ).pipe(switchMap(() => this.api.post('/api/v1/ai/trial/{trial_id}/run/cancel', options)));
        }

        return this.api.post('/api/v1/ai/trial/{trial_id}/run', options);
      },
      readStored: () =>
        this.api.get('/api/v1/ai/trial').pipe(
          map((page) => {
            const updated = [page.new, page.with_result].find((item) => item?.id === trial.id);

            return updated?.current_run ?? updated?.result?.run ?? null;
          }),
        ),
      done: (run) => {
        if (!cancel && run && (run.state === 'running' || run.state === 'finished')) {
          this.watching.set(run.id);
        }

        this.changed();

        if (this.router.url.startsWith(TRIAL + '/label')) {
          const queryParams = trial.result ? {} : { new: 1 };

          void this.router.navigate([TRIAL], { queryParams });
        }
      },
      refused: () => this.page.reload(),
      refusedAction: cancel ? { label: 'Review trial', run: () => this.page.reload() } : undefined,
    });
  }

  // This read can catch a change before asking the server to write. The server still owns the
  // check-and-write boundary.
  private checkTrial(trial: Trial, matches: (latest: Trial) => boolean, changed: string) {
    const setPage = this.page.setter();
    const refused = (detail: string) =>
      new ApiProblem({ kind: 'problem', status: 409, code: 'trial_changed', detail });

    return this.api.get('/api/v1/ai/trial').pipe(
      catchError(() => throwError(() => refused('Couldn’t check the current trial. Try again.'))),
      map((page) => {
        const latest = [page.new, page.with_result].find((item) => item?.id === trial.id);

        if (!latest || !matches(latest)) {
          setPage(page);
          throw refused(changed);
        }
      }),
    );
  }

  deleteTrial(trial: Trial): void {
    if (trial.change_blocked_by || this.saving()) {
      return;
    }

    const deleted = () => {
      this.changed();
      this.toasts.success('Trial deleted');

      if (alertLinks.detection && this.router.url.split('?')[0] === TRIAL) {
        void this.router.navigateByUrl(alertLinks.detection);
      }
    };
    const dialog = confirmDelete(this.surfaces, {
      title: trialWords(trial).deleteTitle,
      names: [],
      consequence: 'Detection stays as it is. This can’t be undone.',
      keep: 'Keep',
      delete: 'Delete trial',
      run: (idempotencyKey) =>
        this.checkTrial(
          trial,
          (latest) =>
            !latest.change_blocked_by &&
            latest.counts.pictures === trial.counts.pictures &&
            latest.result?.run.id === trial.result?.run.id,
          'The trial changed. Close this question and review the current trial before deleting.',
        ).pipe(
          switchMap(() =>
            this.api.delete('/api/v1/ai/trial/{trial_id}', {
              path: { trial_id: trial.id },
              idempotencyKey,
            }),
          ),
        ),
      deletedLater: deleted,
    });

    void dialog.closed.then((yes) => {
      if (yes) {
        deleted();
      }
    });
  }

  deletePictures(trial: Trial, ids: string[], missed: boolean, after: () => void): void {
    if (trial.change_blocked_by || this.saving() || trial.kind !== 'own' || !ids.length) {
      return;
    }

    const count = ids.length;
    const what = count === 1 ? 'this picture' : `these ${count} pictures`;
    const deleted = () => {
      this.changed();
      after();
      this.toasts.success(`${pictures(count)} deleted`);
    };
    const dialog = confirmDelete(this.surfaces, {
      title: `Delete ${what}?`,
      names: [],
      consequence: missed
        ? `Only the ${count} pictures of this failure. This can’t be undone.`
        : 'They’ll be removed from this trial for good. This can’t be undone.',
      keep: 'Keep',
      delete: count === 1 ? 'Delete picture' : `Delete ${count} pictures`,
      run: (idempotencyKey) =>
        this.api.post('/api/v1/ai/trial/{trial_id}/pictures/delete', {
          path: { trial_id: trial.id },
          body: { picture_ids: ids },
          idempotencyKey,
        }),
      deletedLater: deleted,
    });

    void dialog.closed.then((yes) => {
      if (yes) {
        deleted();
      }
    });
  }

  label(
    trial: Trial,
    rows: readonly Picture[],
    value: Label | null,
    after?: () => void,
    offerUndo = false,
  ): void {
    if (trial.kind !== 'own' || !rows.length) {
      return;
    }

    const path = { trial_id: trial.id };
    const pictureIds = rows.map((row) => row.id);

    this.save({
      doing: 'saving the label',
      notDone: 'The label isn’t saved.',
      send: (idempotencyKey) =>
        this.api.put('/api/v1/ai/trial/{trial_id}/labels', {
          path,
          body: { picture_ids: pictureIds, label: value, skipped: value === null },
          idempotencyKey,
        }),
      done: () => {
        this.changed();
        after?.();

        if (offerUndo) {
          this.toasts.success(`Label saved for ${pictures(rows.length)}`, {
            action: { label: 'Undo', run: () => this.undoLabels(trial.id, rows) },
          });
        }
      },
    });
  }

  private async undoLabels(trialId: string, rows: readonly Picture[]): Promise<void> {
    // The label route accepts one label per request. A false alarm can span several labels.
    const groups = new Map<
      string,
      { label: Label | null; skipped: boolean; picture_ids: string[] }
    >();

    for (const row of rows) {
      const key = row.skipped ? 'skipped' : (row.label ?? 'unlabelled');
      const group = groups.get(key);

      if (group) {
        group.picture_ids.push(row.id);
      } else {
        groups.set(key, { label: row.label, skipped: row.skipped, picture_ids: [row.id] });
      }
    }

    await Promise.all(
      [...groups.values()].map((body) =>
        this.saves.run({
          doing: `restoring labels for ${pictures(body.picture_ids.length)}`,
          notDone: 'Couldn’t undo this.',
          send: (idempotencyKey) =>
            this.api.put('/api/v1/ai/trial/{trial_id}/labels', {
              path: { trial_id: trialId },
              body,
              idempotencyKey,
            }),
          done: () => this.changed(),
        }),
      ),
    );
  }

  leaveOut(trial: Trial, ids?: string[]): void {
    if (trial.change_blocked_by || trial.kind !== 'own') {
      return;
    }

    const path = { trial_id: trial.id };

    this.save({
      doing: ids ? `leaving out ${pictures(ids.length)}` : 'removing the pictures',
      notDone: 'The pictures are still there.',
      send: (idempotencyKey) =>
        ids
          ? this.api.post('/api/v1/ai/trial/{trial_id}/pictures/leave-out', {
              path,
              body: { picture_ids: ids },
              idempotencyKey,
            })
          : this.api.post('/api/v1/ai/trial/{trial_id}/pictures/remove-new', {
              path,
              idempotencyKey,
            }),
      readStored: (stored) => {
        const keys = stored?.['picture_ids'];
        const count = stored?.['changed'];

        return of(
          Array.isArray(keys) &&
            keys.every((key): key is string => typeof key === 'string') &&
            typeof count === 'number'
            ? { changed: count, picture_ids: keys }
            : null,
        );
      },
      done: (result) => {
        this.changed();

        if (!result?.changed) {
          return;
        }

        return {
          text: `${pictures(result.changed)} ${ids ? 'left out' : 'removed'}`,
          undo: {
            doing: 'putting the pictures back',
            notDone: 'Couldn’t undo this.',
            send: (idempotencyKey) =>
              this.api.post('/api/v1/ai/trial/{trial_id}/pictures/put-back', {
                path,
                body: { picture_ids: result.picture_ids },
                idempotencyKey,
              }),
            done: () => this.changed(),
          },
        };
      },
    });
  }
}
