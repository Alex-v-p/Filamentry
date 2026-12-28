import { Injectable, computed, inject, signal } from '@angular/core';
import { EMPTY, catchError, ignoreElements, merge, of, switchMap, tap } from 'rxjs';

import { AiState } from '../../../core/ai/ai-state';
import { pendingRun } from '../../../core/ai/run-follow';
import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { SessionCache } from '../../../core/data/session-cache';
import { withAnswerLimit } from '../../../core/saves/answer-limit';
import { SaveActions, type SaveAction } from '../../../core/saves/save-actions';
import { Connection } from '../../../core/shell/connection';
import { SettingsUpdate } from './settings-words';

type Schemas = components['schemas'];
type Saved = Schemas['AiSettingsSaved'];
type DetectionSwitch = Schemas['DetectionSwitchOut'];
type Run = Schemas['RunRow'];

@Injectable({ providedIn: 'root' })
export class AiSettingsActions {
  private readonly api = inject(ApiClient);
  private readonly ai = inject(AiState);
  private readonly saves = inject(SaveActions);
  private readonly connection = inject(Connection);

  private readonly pending = signal<{ subject: string; checking: boolean } | null>(null);
  private readonly activeRetries = signal<ReadonlyMap<string, string | null>>(new Map());
  private readonly revisionNumber = signal(0);

  readonly revision = this.revisionNumber.asReadonly();
  readonly busy = computed(() => this.pending() !== null);
  readonly status = computed(() => {
    const pending = this.pending();

    return pending ? (pending.checking ? 'checking' : 'saving') : 'idle';
  });

  constructor() {
    inject(SessionCache).register(() => {
      this.pending.set(null);
      this.activeRetries.set(new Map());
    });
  }

  saveSettings(body: SettingsUpdate, subject: string, success: string): void {
    this.run(subject, {
      doing: 'saving your AI settings',
      notDone: 'Your AI settings aren’t saved.',
      send: (idempotencyKey) => this.writeSettings(body, idempotencyKey),
      readStored: (result) => of(result as unknown as Saved | null),
      done: (saved) => {
        this.changed();

        return {
          text: success,
          undo: saved?.event_id
            ? this.undoSettings(saved.event_id, saved.cancelled_run_ids)
            : undefined,
        };
      },
      refused: () => this.changed(),
      refusedAction: { label: 'Show newest', run: () => this.changed() },
    });
  }

  writeSettings(body: SettingsUpdate, idempotencyKey: string) {
    const store = this.ai.settings.setter();

    return this.api.put('/api/v1/ai/settings', { body, idempotencyKey }).pipe(
      tap(({ settings }) => {
        if (settings.version >= (this.ai.settings.data()?.version ?? 0)) {
          store(settings);
        }
      }),
    );
  }

  changed(): void {
    this.ai.refresh();
    this.revisionNumber.update((revision) => revision + 1);
  }

  switchCamera(current: DetectionSwitch, isOn: boolean): void {
    this.run('detection', {
      doing: 'changing camera detection',
      notDone: 'Camera detection isn’t changed.',
      send: (idempotencyKey) => this.writeCamera(current, isOn, idempotencyKey),
      readStored: (result) => of(result as unknown as DetectionSwitch | null),
      done: (saved) => {
        this.changed();

        return {
          text: isOn ? 'Camera detection is on' : 'Camera detection is off',
          undo: saved
            ? {
                doing: 'undoing the camera detection change',
                notDone: 'The camera detection change couldn’t be undone.',
                send: (idempotencyKey) => this.writeCamera(saved, current.is_on, idempotencyKey),
                done: () => {
                  this.changed();

                  return { text: 'Camera detection setting restored' };
                },
              }
            : undefined,
        };
      },
      refused: () => this.changed(),
      refusedAction: { label: 'Show newest', run: () => this.changed() },
    });
  }

  testConnection(): void {
    this.run('test', {
      doing: 'testing the AI connection',
      notDone: 'The AI connection test didn’t finish.',
      send: (idempotencyKey) => this.api.post('/api/v1/ai/test', { idempotencyKey }),
      done: () => this.changed(),
    });
  }

  isSaving(subject: string): boolean {
    return this.pending()?.subject === subject;
  }

  hasActiveRetry(id: string): boolean {
    return this.activeRetries().has(id);
  }

  latestRuns(allWaiting: boolean) {
    // A read already in flight when the retry succeeded can't confirm the updated queue.
    const retries = this.activeRetries();

    return this.api.get('/api/v1/ai/latest-runs', { query: { all_waiting: allWaiting } }).pipe(
      switchMap((queue) => {
        const shown = [
          ...queue.running,
          ...queue.waiting,
          ...queue.stopped_by_ai_off,
          ...queue.recent,
        ];
        const reads = [...retries].flatMap(([original, retry]) => {
          if (!retry) {
            return [];
          }

          const row = shown.find(({ id }) => id === retry);

          if (row) {
            this.unlockFinishedRetry(original, retry, row);
            return [];
          }

          // A run can be beyond the waiting limit or already out of the recent list.
          return [
            withAnswerLimit(
              this.api.get('/api/v1/ai/runs/{run_id}', { path: { run_id: retry } }),
            ).pipe(
              tap((run) => this.unlockFinishedRetry(original, retry, run)),
              catchError(() => EMPTY),
              ignoreElements(),
            ),
          ];
        });

        return merge(of(queue), ...reads);
      }),
    );
  }

  private unlockFinishedRetry(original: string, retry: string, run: Pick<Run, 'status'>): void {
    if (pendingRun(run) || this.activeRetries().get(original) !== retry) {
      return;
    }

    this.activeRetries.update((retries) => {
      const active = new Map(retries);

      active.delete(original);
      return active;
    });
  }

  actOnRun(run: Run): void {
    const id = run.id;

    if (!id || run.button_off || run.button === 'details' || this.hasActiveRetry(id)) {
      return;
    }

    const path = { run_id: id };

    if (run.button === 'cancel') {
      this.run(id, {
        doing: 'cancelling the AI run',
        notDone: 'The AI run wasn’t cancelled.',
        send: (idempotencyKey) =>
          this.api.post('/api/v1/ai/runs/{run_id}/cancel', { path, idempotencyKey }),
        done: () => {
          this.changed();

          return {
            text: run.sort === 'tags' ? 'Suggest tags cancelled' : 'AI run cancelled',
            undo: this.putBack([id]),
          };
        },
      });
      return;
    }

    const continuing = run.button === 'continue';

    this.run<{ id: string | null }>(id, {
      doing: continuing ? 'continuing the AI run' : 'trying the AI run again',
      notDone: continuing ? 'The AI run didn’t continue.' : 'The AI run wasn’t tried again.',
      send: (idempotencyKey) =>
        continuing
          ? this.api.post('/api/v1/ai/runs/{run_id}/continue', { path, idempotencyKey })
          : this.api.post('/api/v1/ai/runs/{run_id}/retry', { path, idempotencyKey }),
      readStored: (result) => of(typeof result?.['id'] === 'string' ? { id: result['id'] } : null),
      done: (replacement) => {
        this.activeRetries.update((retries) => new Map(retries).set(id, replacement?.id ?? null));
        this.changed();

        return { text: continuing ? 'Continuation queued' : 'Another try queued' };
      },
    });
  }

  private writeCamera(current: DetectionSwitch, isOn: boolean, idempotencyKey: string) {
    return this.api.put('/api/v1/ai/detection/switch', {
      body: { source: current.source, version: current.version, is_on: isOn },
      idempotencyKey,
    });
  }

  private undoSettings(eventId: string, runIds: string[]): SaveAction<unknown> {
    return {
      doing: 'undoing the AI settings change',
      notDone: 'The AI settings change couldn’t be undone.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/activity/{event_id}/undo', {
          path: { event_id: eventId },
          idempotencyKey,
        }),
      done: () => {
        this.changed();

        if (runIds.length) {
          void this.saves.run(this.putBack(runIds));
          return;
        }

        return { text: 'AI settings restored' };
      },
    };
  }

  private putBack(runIds: string[]): SaveAction<unknown> {
    return {
      doing: 'putting the AI runs back',
      notDone: 'The AI runs couldn’t be put back.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/ai/runs/put-back', {
          body: { run_ids: runIds },
          idempotencyKey,
        }),
      readStored: (result) => of(result),
      done: (result) => {
        this.changed();

        const restored = (result as Schemas['RunsPutBack'] | null)?.put_back;

        if (typeof restored !== 'number') {
          return;
        }

        return { text: restored === 1 ? '1 AI run put back' : `${restored} AI runs put back` };
      },
    };
  }

  private run<Result>(subject: string, action: SaveAction<Result>): void {
    if (this.busy() || this.connection.isOffline()) {
      return;
    }

    const pending = { subject, checking: false };

    this.pending.set(pending);

    void this.saves
      .run({
        ...action,
        done: (result) => {
          this.pending.set(null);

          return action.done(result);
        },
        refused: (problem) => {
          this.pending.set(null);
          action.refused?.(problem);
        },
        refusedAction: action.refusedAction ?? {
          label: 'Try again',
          run: () => this.run(subject, action),
        },
      })
      .then((outcome) => {
        if (outcome === 'no_answer' && this.pending() === pending) {
          this.pending.set({ subject, checking: true });
        }
      });
  }
}
