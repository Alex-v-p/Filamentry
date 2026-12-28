import { Injectable, computed, inject, signal } from '@angular/core';
import { Observable, of } from 'rxjs';

import { AiState } from '../../../core/ai/ai-state';
import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { SaveActions } from '../../../core/saves/save-actions';
import { Connection } from '../../../core/shell/connection';
import { TagActions } from './tag-actions';

type Schema = components['schemas'];
export type RunRow = Schema['RunRow'];
export type TagRunRequest = Schema['TagRunRequest'];

const STOP_REASONS: Readonly<Record<string, string>> = {
  ai_off: 'Stopped, AI was turned off',
  feature_off: 'Stopped, this part of AI was turned off',
  sample_ai_off: 'Stopped, the sample AI was turned off',
  restarted: 'Filamentry restarted',
  ai_unreachable: 'The AI node doesn’t answer',
  ai_timed_out: 'The answer took too long',
  expired: 'The wait for AI ended',
};

export function stopWords(run: RunRow): string | null {
  if (run.stop_reason && Object.hasOwn(STOP_REASONS, run.stop_reason)) {
    return STOP_REASONS[run.stop_reason];
  }

  switch (run.status) {
    case 'failed':
      return 'AI stopped before finishing';
    case 'timed_out':
      return 'The answer took too long';
    default:
      return null;
  }
}

@Injectable({ providedIn: 'root' })
export class TagRuns {
  private readonly ai = inject(AiState);
  private readonly api = inject(ApiClient);
  private readonly connection = inject(Connection);
  private readonly saves = inject(SaveActions);
  private readonly tags = inject(TagActions);

  readonly lastStarted = signal<RunRow | null>(null);
  readonly lastModelRun = signal<{ modelId: string; run: RunRow } | null>(null);
  readonly working = signal(false);

  readonly waitingForNode = computed(() => {
    const settings = this.ai.settings.data();
    const part = settings?.parts.find((entry) => entry.part === 'tags');

    return (
      !this.connection.isOffline() &&
      !!settings?.ai_on &&
      part?.is_on === true &&
      (part.blocked_by === 'no_answer' || settings.node.state === 'unreachable')
    );
  });

  readonly offersAi = computed(() => this.ai.tags() || this.waitingForNode());

  start(request: TagRunRequest, about?: HTMLElement, done?: () => void): void {
    this.save<Schema['TagRunStarted']>(
      'asking for tags',
      (idempotencyKey) => this.api.post('/api/v1/ai/tag-runs', { body: request, idempotencyKey }),
      (result) => {
        if (result?.run) {
          this.lastStarted.set(result.run);
          if (request.model_ids?.length === 1) {
            this.lastModelRun.set({ modelId: request.model_ids[0], run: result.run });
          }
        }

        done?.();
      },
      about,
    );
  }

  command(command: 'cancel' | 'continue' | 'retry', id: string, about?: HTMLElement): void {
    const path = { run_id: id };

    if (command === 'continue') {
      this.save<RunRow>(
        'continuing the tag run',
        (idempotencyKey) =>
          this.api.post('/api/v1/ai/runs/{run_id}/continue', { path, idempotencyKey }),
        (run) => this.lastStarted.set(run),
        about,
      );
      return;
    }

    const url =
      command === 'cancel'
        ? '/api/v1/ai/runs/{run_id}/cancel'
        : '/api/v1/ai/runs/{run_id}/retry';

    this.save<Schema['RunOut']>(
      command === 'cancel' ? 'cancelling the AI run' : 'retrying the tag run',
      (idempotencyKey) => this.api.post(url, { path, idempotencyKey }),
      () => this.lastStarted.set(null),
      about,
    );
  }

  private save<Result>(
    doing: string,
    send: (key: string) => Observable<Result>,
    done: (result: Result | null) => void,
    about?: HTMLElement,
  ): void {
    if (this.working() || this.connection.isOffline()) {
      return;
    }

    this.working.set(true);

    void this.saves.run({
      doing,
      notDone: 'Couldn’t save the AI run.',
      about,
      send,
      readStored: (result) => of(result as unknown as Result),
      done: (result) => {
        this.working.set(false);
        done(result);
        this.tags.refresh();
      },
      refused: () => this.working.set(false),
    });
  }
}
