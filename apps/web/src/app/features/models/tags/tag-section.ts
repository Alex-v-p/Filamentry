/** Tags and the suggestions for them (M10, M11). A tag is saved at once. */
import { Component, computed, inject, signal } from '@angular/core';
import { Router } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Connection } from '../../../core/shell/connection';
import { TagInput } from '../../library/tags/tag-input';
import { Button } from '../../../shared/ui/button/button';
import { Icon } from '../../../shared/ui/icon/icon';
import { MenuEntry, Surfaces, openMenu } from '../../../shared/ui/surface';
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
  imports: [Button, Icon, TagInput],
  templateUrl: './tag-section.html',
})
export class TagSection {
  protected readonly store = inject(ModelStore);

  protected readonly connection = inject(Connection);

  private readonly api = inject(ApiClient);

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

  protected readonly suggested = computed(() => this.groups().suggested);

  protected readonly shown = computed(() => this.kept().slice(0, this.shownCount()));

  protected readonly hidden = computed(() => this.kept().length - this.shown().length);

  protected readonly names = computed(() => this.kept().map((tag) => tag.tag));

  protected readonly moreStep = MORE_PER_STEP;

  protected readonly isAddedByAi = isAddedByAi;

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

  protected decide(tag: TagView, accept: boolean, origin: EventTarget | null): void {
    void this.saves.run(
      {
        doing: `the suggestion ${tag.tag}`,
        notDone: accept ? 'Couldn’t add the tag.' : 'Couldn’t reject the tag.',
        about: origin as HTMLElement,
        show: () =>
          this.showTags((tags) => (accept ? withTag(tags, tag.tag) : withoutTag(tags, tag.tag))),
        done: accept ? `Added “${tag.tag}”` : `Won’t suggest “${tag.tag}” here again`,
        send: (idempotencyKey) =>
          this.api.post('/api/v1/library/tag-proposals/{proposal_id}/decision', {
            path: { proposal_id: tag.proposal_id! },
            body: { accept },
            idempotencyKey,
          }),
      },
      this.reload,
    );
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

      void this.router.navigate(['/'], { queryParams: found ? { tag: found.id } : {} });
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

    if (isAddedByAi(tag)) {
      entries.push({
        text: 'Keep as mine',
        unavailable: offline,
        run: () => this.keep(tag, origin),
      });
    }

    return entries;
  }
}
