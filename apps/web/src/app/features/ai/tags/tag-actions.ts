import { Injectable, inject, signal } from '@angular/core';
import { of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { SaveAction, SaveActions } from '../../../core/saves/save-actions';
import { Toasts } from '../../../shared/ui/toast';
import {
  DecisionResult,
  TagDecision,
  canUndo,
  decisionError,
  decisionText,
} from './tag-words';

type Schema = components['schemas'];
type AutomaticAction = 'undo' | 'put-back' | 'keep';

const AUTOMATIC_TEXT = {
  undo: 'AI tags removed',
  'put-back': 'AI tags put back',
  keep: 'Tags kept as yours',
} satisfies Record<AutomaticAction, string>;

@Injectable({ providedIn: 'root' })
export class TagActions {
  private readonly api = inject(ApiClient);
  private readonly saves = inject(SaveActions);
  private readonly toasts = inject(Toasts);
  private readonly pending = signal<ReadonlySet<string>>(new Set());
  private readonly revision = signal(0);

  readonly changed = this.revision.asReadonly();

  /** An Undo from a toast can bring a row back while its page is still open. */
  readonly reopened = signal<readonly string[]>([]);

  busy(id: string): boolean {
    return this.pending().has(id);
  }

  refresh(): void {
    this.revision.update((value) => value + 1);
  }

  decide(
    decisions: TagDecision[],
    about?: HTMLElement,
    finished?: (results: DecisionResult[]) => void,
  ): void {
    this.run(
      decisions.map((one) => one.suggestion_id),
      this.decisionAction(decisions, about, finished),
    );
  }

  allowAgain(id: string, about: HTMLElement): void {
    this.run<Schema['AllowedAgain']>([id], {
      doing: 'allowing the tag again',
      notDone: 'Couldn’t allow the tag again.',
      about,
      send: (idempotencyKey) =>
        this.api.post('/api/v1/ai/tag-suggestions/allow-again', {
          body: { suggestion_ids: [id] },
          idempotencyKey,
        }),
      readStored: (result) => of(result as unknown as Schema['AllowedAgain']),
      done: (result) =>
        result?.allowed
          ? {
              text: 'Tag allowed again',
              undo: this.decisionAction([{ decision: 'undo', suggestion_id: id }], about),
            }
          : undefined,
    });
  }

  automatic(
    action: AutomaticAction,
    ids: string[],
    about: HTMLElement,
    finished?: () => void,
  ): void {
    this.run(ids, this.automaticAction(action, ids, about, finished));
  }

  private undoDecisions(results: DecisionResult[]): TagDecision[] {
    return results.flatMap(({ suggestion }) =>
      suggestion ? [{ decision: 'undo', suggestion_id: suggestion.id } as const] : [],
    );
  }

  private decisionAction(
    decisions: TagDecision[],
    about?: HTMLElement,
    finished?: (results: DecisionResult[]) => void,
  ): SaveAction<Schema['TagDecisionResults']> {
    return {
      doing: 'the tag decisions',
      notDone: 'Couldn’t save the tag decisions.',
      about,
      send: (idempotencyKey) =>
        this.api.post('/api/v1/ai/tag-suggestions/decide', {
          body: { decisions },
          idempotencyKey,
        }),
      readStored: (result) => of(result as unknown as Schema['TagDecisionResults']),
      done: (answer) => {
        if (!answer?.results) {
          this.refresh();
          return;
        }

        const results = answer.results;
        finished?.(results);

        const saved = results.filter((result) => result.error_code === null);
        const failed = results.filter((result) => result.error_code !== null);
        const byId = new Map(decisions.map((decision) => [decision.suggestion_id, decision]));
        const reopened = saved.filter(
          (result) => byId.get(result.suggestion_id)?.decision === 'undo',
        );
        if (reopened.length) {
          this.reopened.set(reopened.map((result) => result.suggestion_id));
          this.refresh();
        }

        const undo = this.undoDecisions(
          saved.filter((result) => {
            const decision = byId.get(result.suggestion_id);
            return decision && canUndo(result, decision.decision);
          }),
        );

        if (failed.length) {
          const message =
            failed.length === 1
              ? decisionError(failed[0].error_code)
              : `Couldn’t save ${failed.length} tag decisions.`;

          this.toasts.error(message, { about });
        }

        if (saved.length > 1) {
          for (const result of saved) {
            if (result.message) {
              this.toasts.success(result.message, { about });
            }
          }
        }

        if (saved.length) {
          const decision = byId.get(saved[0].suggestion_id);
          const text =
            saved.length === 1 && decision
              ? decisionText(saved[0], decision)
              : `Saved ${saved.length} tag decisions`;

          return { text, undo: undo.length ? this.decisionAction(undo, about) : undefined };
        }

        this.refresh();
        return;
      },
    };
  }

  private automaticAction(
    action: AutomaticAction,
    ids: string[],
    about: HTMLElement,
    finished?: () => void,
  ): SaveAction<Schema['AutomaticTagsChanged']> {
    const path = {
      undo: '/api/v1/ai/automatic-tags/undo',
      'put-back': '/api/v1/ai/automatic-tags/put-back',
      keep: '/api/v1/ai/automatic-tags/keep',
    } as const;

    return {
      doing: 'the tags added by AI',
      notDone: 'Couldn’t change the tags added by AI.',
      about,
      send: (idempotencyKey) =>
        this.api.post(path[action], { body: { suggestion_ids: ids }, idempotencyKey }),
      readStored: (result) => of(result as unknown as Schema['AutomaticTagsChanged']),
      done: (answer) => {
        this.refresh();
        finished?.();

        if (!answer?.changed) {
          return;
        }

        if (action === 'undo') {
          this.toasts.success(AUTOMATIC_TEXT[action], {
            about,
            action: { label: 'Put back', run: () => this.automatic('put-back', ids, about) },
          });
          return;
        }

        const eventIds = answer.event_ids ?? [];
        return {
          text: AUTOMATIC_TEXT[action],
          undo: action === 'keep' && eventIds.length ? this.undoKeep(eventIds, about) : undefined,
        };
      },
    };
  }

  private undoKeep(eventIds: string[], about: HTMLElement): SaveAction<unknown> {
    return {
      doing: 'undoing Keep as mine',
      notDone: 'Couldn’t undo Keep as mine.',
      about,
      send: (idempotencyKey) =>
        this.api.post('/api/v1/library/undo', {
          body: { event_ids: eventIds },
          idempotencyKey,
        }),
      done: () => {
        this.refresh();

        return { text: 'Undone' };
      },
      refused: () => this.refresh(),
    };
  }

  private run<Result>(ids: string[], action: SaveAction<Result>): void {
    if (!ids.length || ids.some((id) => this.busy(id))) {
      return;
    }

    this.pending.update((pending) => new Set([...pending, ...ids]));

    const finish = () => {
      this.pending.update((pending) => new Set([...pending].filter((id) => !ids.includes(id))));
      this.refresh();
    };

    void this.saves.run({
      ...action,
      done: (result) => {
        const message = action.done(result);
        finish();

        return message;
      },
      refused: () => {
        action.refused?.();
        finish();
      },
    });
  }
}
