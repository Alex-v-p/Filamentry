/** Tags and the suggestions for them (M10, M11). A tag is saved at once. */
import {
  Component,
  computed,
  effect,
  inject,
  linkedSignal,
  signal,
  untracked,
} from '@angular/core';
import { Router } from '@angular/router';

import { AiState } from '../../../core/ai/ai-state';
import { RunFollow, pendingRun } from '../../../core/ai/run-follow';
import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { withAnswerLimit } from '../../../core/saves/answer-limit';
import { Connection } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import { Icon } from '../../../shared/ui/icon/icon';
import { SampleMark } from '../../../shared/ui/numbers';
import { MenuEntry, Surfaces, openMenu } from '../../../shared/ui/surface';
import { openSuggestTagsDialog } from '../../ai/tags/suggest-tags-dialog';
import { SuggestionRow } from '../../ai/tags/suggestion-row';
import { TagActions } from '../../ai/tags/tag-actions';
import { TagRuns } from '../../ai/tags/tag-runs';
import { TagDecision, alreadyDecided, decisionError } from '../../ai/tags/tag-words';
import { libraryLinks } from '../../library/data/library-links';
import { TagInput } from '../../library/tags/tag-input';
import { ModelSaves } from '../data/model-saves';
import { ModelStore } from '../data/model-store';
import type { TagView } from '../data/model-types';
import { openTagDialog } from './tag-dialog';
import {
  FIRST_SHOWN,
  MORE_PER_STEP,
  isAddedByAi,
  tagGroups,
  withTag,
  withoutTag,
} from './tag-rules';

@Component({
  selector: 'app-tag-section',
  imports: [Button, Icon, SampleMark, SuggestionRow, TagInput],
  templateUrl: './tag-section.html',
})
export class TagSection {
  protected readonly store = inject(ModelStore);

  protected readonly connection = inject(Connection);

  private readonly api = inject(ApiClient);

  private readonly follower = inject(RunFollow);

  private readonly ai = inject(AiState);

  protected readonly aiTags = inject(TagActions);

  protected readonly runs = inject(TagRuns);

  private readonly saves = inject(ModelSaves);

  private readonly surfaces = inject(Surfaces);

  private readonly router = inject(Router);

  protected readonly isAdding = signal(false);

  protected readonly typed = signal('');

  protected readonly shownCount = signal(FIRST_SHOWN);

  protected readonly allTags = createResource({
    params: () => (this.isAdding() ? true : undefined),
    load: () => this.api.get('/api/v1/library/tags'),
  });

  private readonly groups = computed(() => tagGroups(this.store.data()?.model.tags ?? []));

  protected readonly kept = computed(() => this.groups().kept);

  protected readonly suggestions = createResource({
    params: () => {
      const model = this.store.data()?.model;

      if (!model || model.is_archived) {
        return undefined;
      }

      return {
        id: model.id,
        readAt: this.store.page.updatedAt(),
        restored: this.connection.restored(),
      };
    },
    load: ({ id }) =>
      withAnswerLimit(
        this.api.get('/api/v1/ai/models/{model_id}/suggestions', { path: { model_id: id } }),
      ),
  });

  private readonly decisions = linkedSignal<string | undefined, ReadonlyMap<string, string>>({
    source: () => this.store.modelId(),
    computation: () => new Map(),
  });

  private readonly closed = linkedSignal<string | undefined, ReadonlySet<string>>({
    source: () => this.store.modelId(),
    computation: () => new Set(),
  });

  protected readonly suggested = computed(() =>
    (this.suggestions.data()?.tags ?? []).filter(
      (tag) => tag.state === 'open' && !this.closed().has(tag.id),
    ),
  );

  protected readonly canSuggest = computed(() => {
    const model = this.store.data()?.model;

    return (
      !!model &&
      !model.is_archived &&
      !model.own_tags_only &&
      this.ai.tags() &&
      (!this.ai.sample() || model.is_demo)
    );
  });

  protected readonly activeTagRun = computed(() => {
    const work = this.runs.lastModelRun();

    return work && work.modelId === this.store.modelId() && pendingRun(work.run) ? work.run : null;
  });

  constructor() {
    effect((onCleanup) => {
      const id = this.activeTagRun()?.id;

      if (!id) {
        return;
      }

      const subscription = this.follower.details(id).subscribe((run) => {
        if (run && !pendingRun(run)) {
          this.runs.lastModelRun.update((current) => (current?.run.id === id ? null : current));
          this.suggestions.reload();
        }
      });

      onCleanup(() => subscription.unsubscribe());
    });

    let lastChange = this.aiTags.changed();
    effect(() => {
      const changed = this.aiTags.changed();

      if (lastChange !== changed) {
        lastChange = changed;
        untracked(() => this.store.reload());
      }
    });

    effect(() => {
      const opened = this.aiTags.reopened();

      if (opened.length) {
        untracked(() =>
          this.closed.update((ids) => new Set([...ids].filter((id) => !opened.includes(id)))),
        );
      }
    });
  }

  protected suggestionError(id: string): string | null {
    return this.decisions().get(id) ?? null;
  }

  protected automaticId(tag: TagView): string | undefined {
    return this.suggestions.data()?.tags.find((one) => one.is_automatic && one.tag === tag.tag)?.id;
  }

  protected isAutomatic(tag: TagView): boolean {
    return isAddedByAi(tag) || !!this.automaticId(tag);
  }

  protected automaticSample(tag: TagView): boolean {
    const suggestion = this.suggestions
      .data()
      ?.tags.find((one) => one.is_automatic && one.tag === tag.tag);

    return suggestion?.sample ?? tag.origin === 'sample_ai';
  }

  protected suggest(event: Event): void {
    const model = this.store.data()?.model;
    if (model && !this.activeTagRun()) {
      openSuggestTagsDialog(
        this.surfaces,
        { modelIds: [model.id], label: model.name },
        event.currentTarget as HTMLElement,
      );
    }
  }

  protected lookAgain(origin: HTMLElement): void {
    const id = this.store.modelId();

    if (id && !this.activeTagRun()) {
      this.runs.start({ model_ids: [id], with_rules: true, with_ai: this.canSuggest() }, origin);
    }
  }

  protected cancelRun(event: Event): void {
    const id = this.activeTagRun()?.id;

    if (id) {
      this.runs.command('cancel', id, event.currentTarget as HTMLElement);
    }
  }

  protected automatic(action: 'undo' | 'keep', tag: TagView, target: EventTarget | null): void {
    const origin = target as HTMLElement;
    const id = this.automaticId(tag);

    if (id) {
      this.aiTags.automatic(action, [id], origin);
    } else if (action === 'keep') {
      this.keep(tag, origin);
    } else {
      this.remove(tag, origin);
    }
  }

  protected readonly shown = computed(() => this.kept().slice(0, this.shownCount()));

  protected readonly hidden = computed(() => this.kept().length - this.shown().length);

  protected readonly names = computed(() => this.kept().map((tag) => tag.tag));

  protected readonly moreStep = MORE_PER_STEP;
  protected readonly shownInitially = FIRST_SHOWN;

  private readonly reload = () => this.store.reload();

  private showTags(change: (tags: readonly TagView[]) => TagView[]): void {
    this.store.changeModel({ tags: change(this.store.data()?.model.tags ?? []) });
  }

  protected showMore(): void {
    this.shownCount.update((count) => count + MORE_PER_STEP);
  }

  protected showFewer(): void {
    this.shownCount.set(FIRST_SHOWN);
  }

  protected add(words: readonly string[]): void {
    for (const word of words) {
      void this.saves.run(
        {
          doing: `adding the tag ${word}`,
          notDone: `The tag “${word}” isn’t added.`,
          show: () => this.showTags((tags) => withTag(tags, word)),
          done: `Added “${word}”`,
          send: (idempotencyKey) =>
            this.api.post('/api/v1/library/models/{model_id}/tags', {
              path: { model_id: this.store.modelId()! },
              body: { tag: word },
              idempotencyKey,
            }),
        },
        this.reload,
      );
    }
  }

  protected remove(tag: TagView, origin: EventTarget | null): void {
    void this.saves.run(
      {
        doing: `removing the tag ${tag.tag}`,
        notDone: 'Couldn’t remove the tag.',
        about: origin as HTMLElement,
        show: () => this.showTags((tags) => withoutTag(tags, tag.tag)),
        done: `Removed “${tag.tag}”`,
        send: (idempotencyKey) =>
          this.api.post('/api/v1/library/models/{model_id}/tags/remove', {
            path: { model_id: this.store.modelId()! },
            body: { tag: tag.tag },
            idempotencyKey,
          }),
      },
      this.reload,
    );
  }

  protected keep(tag: TagView, origin: EventTarget | null): void {
    void this.saves.run(
      {
        doing: `keeping the tag ${tag.tag}`,
        notDone: 'Couldn’t keep the tag.',
        about: origin as HTMLElement,
        show: () => this.showTags((tags) => withTag(tags, tag.tag)),
        done: `“${tag.tag}” is yours now`,
        send: (idempotencyKey) =>
          this.api.post('/api/v1/library/models/{model_id}/tags/keep', {
            path: { model_id: this.store.modelId()! },
            body: { tag: tag.tag },
            idempotencyKey,
          }),
      },
      this.reload,
    );
  }

  protected decide(decision: TagDecision): void {
    const modelId = this.store.modelId();

    this.aiTags.decide([decision], undefined, ([result]) => {
      if (!result || this.store.modelId() !== modelId) {
        return;
      }

      if (result.error_code) {
        this.decisions.update((errors) =>
          new Map(errors).set(result.suggestion_id, decisionError(result.error_code)),
        );

        if (alreadyDecided(result.error_code)) {
          this.closed.update((ids) => new Set([...ids, result.suggestion_id]));
        }
      } else {
        this.closed.update((ids) => new Set([...ids, result.suggestion_id]));
      }
    });
  }

  protected allowSuggestions(isAllowed: boolean): void {
    void this.saves.run(
      {
        doing: 'the tag suggestions',
        notDone: 'Couldn’t change the suggestions.',
        show: () => this.store.changeModel({ own_tags_only: !isAllowed }),
        done: isAllowed ? 'Suggestions allowed' : 'Keeping your own tags',
        send: (idempotencyKey) =>
          this.api.put('/api/v1/library/models/{model_id}/own-tags', {
            path: { model_id: this.store.modelId()! },
            body: { own_tags_only: !isAllowed },
            idempotencyKey,
          }),
      },
      this.reload,
    );
  }

  protected openTagMenu(tag: TagView, origin: EventTarget | null): void {
    openMenu(this.surfaces, {
      title: `More for the tag ${tag.tag}`,
      origin: origin as HTMLElement,
      entries: this.entries(tag, origin as HTMLElement),
    });
  }

  /** The library's address names a tag by its id, which the model doesn't carry. */
  private showModelsWith(tag: TagView): void {
    this.api.get('/api/v1/library/tags').subscribe((list) => {
      const found = list.tags.find((one) => one.name === tag.tag);

      void this.router.navigate([libraryLinks.allModels], {
        queryParams: found ? { tag: found.id } : {},
      });
    });
  }

  private entries(tag: TagView, origin: HTMLElement): MenuEntry[] {
    const offline = this.connection.isOffline() ? 'No connection.' : undefined;
    const entries: MenuEntry[] = [
      {
        text: 'Show models with this tag',
        unavailable: offline,
        run: () => this.showModelsWith(tag),
      },
      {
        text: 'Change this tag here',
        unavailable: offline,
        run: () => openTagDialog(this.surfaces, { store: this.store, tag: tag.tag }, origin),
      },
      {
        text: 'Remove from this model',
        unavailable: offline,
        run: () => this.remove(tag, origin),
      },
    ];

    if (this.isAutomatic(tag)) {
      entries.push({
        text: 'Keep as mine',
        unavailable: offline,
        run: () => this.automatic('keep', tag, origin),
      });
    }

    return entries;
  }
}
