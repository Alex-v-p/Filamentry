import {
  Component,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  effect,
  inject,
  linkedSignal,
  signal,
  untracked,
  viewChild,
} from '@angular/core';
import { of } from 'rxjs';

import { AiState } from '../../../core/ai/ai-state';
import { RunFollow, pendingRun } from '../../../core/ai/run-follow';
import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';
import { formatDate } from '../../../core/format/instant';
import { withAnswerLimit } from '../../../core/saves/answer-limit';
import { SaveAction, SaveActions } from '../../../core/saves/save-actions';
import { Connection } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import { SampleMark } from '../../../shared/ui/numbers';
import { Surfaces, protectChanges } from '../../../shared/ui/surface';
import { evidenceText } from '../../ai/tags/tag-words';
import { Done, ModelSaves } from '../data/model-saves';
import { ModelStore } from '../data/model-store';
import { EditValues, editBody, editValues } from '../edit/edit-values';
import { askQuestion } from '../states/question-dialog';
import { FoldedText } from './folded-text';

type Schema = components['schemas'];
type Run = Schema['RunRow'];
type DescriptionChoice = Schema['DescriptionChoice'];
type Suggestion = Schema['SuggestedDescription'];

const MAX_DESCRIPTION = 500;

@Component({
  selector: 'app-description-suggestions',
  imports: [Button, FoldedText, SampleMark],
  templateUrl: './description-suggestions.html',
  host: { class: 'block min-w-0' },
})
export class DescriptionSuggestions {
  private readonly ai = inject(AiState);
  private readonly api = inject(ApiClient);
  private readonly follower = inject(RunFollow);
  private readonly injector = inject(Injector);
  private readonly actions = inject(SaveActions);
  private readonly saves = inject(ModelSaves);
  private readonly surfaces = inject(Surfaces);
  protected readonly store = inject(ModelStore);
  protected readonly offline = inject(Connection).isOffline;

  protected readonly canSuggest = computed(() => {
    const model = this.store.data()?.model;

    return (
      !!model &&
      !model.is_archived &&
      this.ai.descriptions() &&
      (!this.ai.sample() || model.is_demo)
    );
  });

  protected readonly awaitingNode = computed(() => {
    const settings = this.ai.settings.data();

    return !!settings?.ai_on && settings.descriptions_on && settings.node.state === 'unreachable';
  });

  protected readonly suggestions = createResource({
    params: () => {
      const model = this.store.data()?.model;

      return model && !model.is_archived
        ? { id: model.id, readAt: this.store.page.updatedAt() }
        : undefined;
    },
    load: ({ id }) =>
      withAnswerLimit(
        this.api.get('/api/v1/ai/models/{model_id}/suggestions', { path: { model_id: id } }),
      ),
    keepPrevious: true,
  });

  protected readonly kept = createResource({
    params: () => {
      const model = this.store.data()?.model;

      return model?.description_origin
        ? { id: model.id, origin: model.description_origin }
        : undefined;
    },
    load: ({ id }) =>
      withAnswerLimit(
        this.api.get('/api/v1/ai/models/{model_id}/summary', { path: { model_id: id } }),
      ),
  });

  private readonly requested = linkedSignal<string | undefined, Run | null>({
    source: () => this.store.modelId(),
    computation: () => null,
  });

  private readonly suggestionId = linkedSignal<string | undefined, string | null>({
    source: () => this.store.modelId(),
    computation: () => null,
  });

  protected readonly suggestion = computed(() => {
    const value = this.suggestions.outdated() ? null : this.suggestions.data()?.description;

    return value?.status === 'pending' && value.id !== this.suggestionId() ? value : null;
  });

  protected readonly suggestedText = computed(() => {
    const suggestion = this.suggestion();

    return suggestion ? evidenceText(suggestion.parts) : '';
  });

  protected readonly run = computed(
    () =>
      this.requested() ??
      (!this.suggestions.outdated() ? this.suggestions.data()?.description_run : null) ??
      null,
  );
  protected readonly running = computed(() => {
    const run = this.run();

    return !!run && pendingRun(run);
  });

  protected readonly noSuggestion = computed(() => {
    const run = this.run();

    return run && !this.running() && run.status !== 'cancelled';
  });

  protected readonly date = formatDate;
  protected readonly saving = signal(false);
  protected readonly editing = linkedSignal<string | undefined, EditValues | null>({
    source: () => this.store.modelId(),
    computation: () => null,
  });
  protected readonly edited = signal('');
  protected readonly error = signal<string | null>(null);
  protected readonly length = computed(() => [...this.edited()].length);
  protected readonly maximum = MAX_DESCRIPTION;
  private readonly editor = viewChild<ElementRef<HTMLTextAreaElement>>('editor');

  constructor() {
    protectChanges(() => {
      const entry = this.editing();

      return entry && entry.description !== this.edited() && !this.saving()
        ? 'Your changes to the description aren’t saved.'
        : null;
    });

    effect((onCleanup) => {
      const run = this.run();

      if (!run?.id || !this.running()) {
        return;
      }

      const subscription = this.follower.details(run.id).subscribe((latest) => {
        if (latest && !pendingRun(latest)) {
          this.requested.set(latest);
          this.suggestions.reload();
        }
      });

      onCleanup(() => subscription.unsubscribe());
    });

    effect(() => {
      const server = this.suggestions.data();
      const model = this.store.data()?.model;

      if (server && model && !this.suggestions.outdated()) {
        untracked(() => {
          const run = this.requested();
          if (run?.status === 'succeeded' && server.description) {
            this.requested.set(null);
          }
        });
      }
    });
  }

  protected start(event: Event): void {
    const id = this.store.modelId();

    if (!id || !this.canSuggest() || this.running() || this.saving()) {
      return;
    }

    this.save<Run>({
      doing: 'asking for a description',
      notDone: 'Couldn’t ask for a description.',
      about: event.currentTarget as HTMLElement,
      send: (idempotencyKey) =>
        this.api.post('/api/v1/ai/models/{model_id}/description', {
          path: { model_id: id },
          idempotencyKey,
        }),
      readStored: (result) => of(result as unknown as Run),
      done: (run) => {
        if (this.store.modelId() === id) {
          this.requested.set(run?.id ? run : null);
          this.suggestions.reload();
        }
      },
    });
  }

  protected cancelRun(event: Event): void {
    const runId = this.run()?.id;
    const modelId = this.store.modelId();

    if (!runId || this.saving()) {
      return;
    }

    this.save({
      doing: 'cancelling the description suggestion',
      notDone: 'Couldn’t cancel the description suggestion.',
      about: event.currentTarget as HTMLElement,
      send: (idempotencyKey) =>
        this.api.post('/api/v1/ai/runs/{run_id}/cancel', {
          path: { run_id: runId },
          idempotencyKey,
        }),
      done: () => {
        if (modelId === this.store.modelId()) {
          this.requested.set(null);
          this.suggestions.reload();
        }
      },
    });
  }

  protected decide(suggestion: Suggestion, decision: DescriptionChoice, event: Event): void {
    if (this.saving() || (decision === 'accept' && suggestion.changed_since)) {
      return;
    }

    this.save(this.decisionAction(suggestion.id, decision, event.currentTarget as HTMLElement));
  }

  private decisionAction(
    id: string,
    decision: DescriptionChoice,
    about: HTMLElement,
  ): SaveAction<Suggestion> {
    const modelId = this.store.modelId();

    return {
      doing: 'the description decision',
      notDone: 'Couldn’t save the description decision.',
      about,
      send: (idempotencyKey) =>
        this.api.post('/api/v1/ai/descriptions/{suggestion_id}/decide', {
          path: { suggestion_id: id },
          body: { decision },
          idempotencyKey,
        }),
      refused: () => this.suggestions.reload(),
      done: () => {
        if (modelId === this.store.modelId()) {
          this.suggestionId.set(decision === 'undo' ? null : id);
          this.store.reload();
          this.suggestions.reload();
        }

        switch (decision) {
          case 'accept':
            return { text: 'Description accepted', undo: this.decisionAction(id, 'undo', about) };
          case 'reject':
            return { text: 'Description rejected', undo: this.decisionAction(id, 'undo', about) };
          case 'drop':
            return { text: 'Suggestion dropped' };
          case 'undo':
            return { text: 'Undone' };
        }
      },
    };
  }

  protected write(text: string): void {
    const model = this.store.data()?.model;
    if (!model || model.is_archived || this.saving()) {
      return;
    }

    this.editing.set(editValues(model));
    this.edited.set(text);
    this.error.set(null);
    afterNextRender(() => this.editor()?.nativeElement.focus(), { injector: this.injector });
  }

  protected async cancelEdit(event: Event): Promise<void> {
    event.preventDefault();
    event.stopPropagation();

    if (this.saving()) {
      return;
    }

    const entry = this.editing();

    if (
      entry?.description === this.edited() ||
      (await askQuestion(
        this.surfaces,
        {
          title: 'Leave without saving?',
          text: 'Your changes to the description aren’t saved.',
          keep: 'Keep editing',
          confirm: 'Discard changes',
        },
        this.editor()!.nativeElement,
      ))
    ) {
      this.editing.set(null);
    }
  }

  protected saveEdit(event: Event): void {
    event.preventDefault();
    const entry = this.editing();
    const modelId = this.store.modelId();

    if (!entry || !modelId || this.saving() || this.offline()) {
      return;
    }

    if (this.length() > MAX_DESCRIPTION) {
      this.error.set('Enter up to 500 characters.');
      this.editor()?.nativeElement.focus();
      return;
    }

    const body = editBody({ ...entry, description: this.edited() });

    this.save<Done>({
      doing: 'saving the description',
      notDone: 'Couldn’t save the description.',
      send: (idempotencyKey) =>
        this.api.put('/api/v1/library/models/{model_id}/details', {
          path: { model_id: modelId },
          body,
          idempotencyKey,
        }),
      readStored: (result) => of(result as unknown as Done),
      done: (result) => {
        if (this.store.modelId() === modelId) {
          this.editing.set(null);
          this.saves.saved(result, 'Description saved', () => this.store.reload());
        }
      },
    });
  }

  private save<Result>(action: SaveAction<Result>): void {
    if (this.saving() || this.offline()) {
      return;
    }

    this.saving.set(true);

    void this.actions.run({
      ...action,
      refused: (problem) => {
        this.saving.set(false);
        action.refused?.(problem);
      },
      done: (result) => {
        this.saving.set(false);
        return action.done(result);
      },
    });
  }
}
