/** Review several (B44): at most 50 files, each added with its own key. */
import { Component, computed, effect, inject, input, signal, untracked } from '@angular/core';
import { Router, RouterLink } from '@angular/router';

import { PendingSaves } from '../../../core/saves/pending-saves';
import { SaveActions } from '../../../core/saves/save-actions';
import type { SaveEnd } from '../../../core/saves/tracked-save';
import { questionTitle } from '../../../shared/adding/question-words';
import { Note } from '../../../shared/ui/feedback';
import { protectChanges } from '../../../shared/ui/surface/leave-page';
import { Toasts } from '../../../shared/ui/toast';
import { DraftStore } from '../../add/data/draft-store';
import type { ImportDetail } from '../../add/data/import-types';
import { ImportsApi } from '../../add/data/imports-api';
import { TagPicker } from '../../add/fields/tag-picker';
import { MOST_TO_REVIEW } from '../data/list-words';

const WHILE_READING_MS = 2_000;

interface Entry {
  id: string;
  store: DraftStore;
}

/** A file that wasn't added, or of which nobody knows yet. */
interface Failure {
  id: string;
  kind: 'bad' | 'warn';
  text: string;
}

export type Standing = 'loading' | 'ready' | 'answer_first' | 'gone';

/** Only a file whose page has "Add" as its main button is ready. */
export function standingOf(detail: ImportDetail | null, onePart: boolean): Standing {
  if (!detail) {
    return 'loading';
  }

  if (detail.status === 'added' || detail.status === 'discarded') {
    return 'gone';
  }

  const review = detail.review;
  const hasParts = (review?.parts.length ?? 0) > 1 && !onePart;

  if (!review?.can_save || detail.next_question || hasParts) {
    return 'answer_first';
  }

  return 'ready';
}

@Component({
  selector: 'app-review-several-page',
  imports: [Note, RouterLink, TagPicker],
  templateUrl: './review-several-page.html',
  host: { class: 'block' },
})
export class ReviewSeveralPage {
  /** From the address: the IDs with commas between. */
  readonly ids = input('');

  private readonly api = inject(ImportsApi);

  private readonly router = inject(Router);

  private readonly toasts = inject(Toasts);

  private readonly pending = inject(PendingSaves);

  private readonly actions = inject(SaveActions);

  private readonly entries = signal<Entry[]>([]);

  private readonly unticked = signal<ReadonlySet<string>>(new Set());

  /** Sent without an answer: not to be added again while the look-up goes on. */
  private readonly unanswered = signal<ReadonlySet<string>>(new Set());

  protected readonly forAllCollection = signal('');

  protected readonly forAllTag = signal('');

  protected readonly isAdding = signal(false);

  protected readonly failed = signal<Failure[]>([]);

  protected readonly rows = computed(() =>
    this.entries().map(({ id, store }) => {
      const detail = store.detail();
      const draft = store.draft();
      const standing = standingOf(detail, !!draft.one_part);
      const kind = draft.belongs_to?.kind;

      return {
        id,
        store,
        detail,
        standing,
        isNewModel: !kind || kind === 'new_model',
        name: draft.name ?? detail?.filled_in.name ?? '',
        collection: draft.collection ?? detail?.filled_in.collection ?? '',
        tags: draft.tags ?? [],
        suggested: (detail?.filled_in.suggested_tags ?? []).filter(
          (tag) => !(draft.tags ?? []).includes(tag),
        ),
        question: detail?.next_question ? questionTitle(detail.next_question.code) : '',
        isTicked: !this.unticked().has(id),
      };
    }),
  );

  protected readonly ready = computed(() => this.rows().filter((row) => row.standing === 'ready'));

  protected readonly waiting = computed(() =>
    this.rows().filter((row) => row.standing === 'answer_first'),
  );

  protected readonly loading = computed(() =>
    this.rows().filter((row) => row.standing === 'loading'),
  );

  protected readonly chosen = computed(() =>
    this.ready().filter((row) => row.isTicked && !this.unanswered().has(row.id)),
  );

  protected readonly commonCollection = computed(() => {
    const names = new Set(this.ready().map((row) => row.collection));

    return names.size === 1 ? [...names][0] : null;
  });

  constructor() {
    this.openStores();
    this.keepFresh();
    protectChanges(() =>
      this.entries().some((entry) => entry.store.notSaved())
        ? 'Your last change isn’t saved.'
        : null,
    );
  }

  protected rename(store: DraftStore, field: 'name' | 'collection', event: Event): void {
    store.change({ [field]: (event.target as HTMLInputElement).value });
  }

  protected save(store: DraftStore): void {
    void store.flush();
  }

  protected setTags(store: DraftStore, tags: string[]): void {
    store.change({ tags }, true);
  }

  protected tick(id: string): void {
    const next = new Set(this.unticked());

    if (!next.delete(id)) {
      next.add(id);
    }

    this.unticked.set(next);
  }

  protected collectionForAll(): void {
    const collection = this.forAllCollection().trim();

    if (collection) {
      for (const row of this.ready()) {
        row.store.change({ collection }, true);
      }
    }
  }

  protected tagForAll(event: Event): void {
    event.preventDefault();

    const tag = this.forAllTag().trim();

    if (!tag) {
      return;
    }

    for (const row of this.ready()) {
      if (!row.tags.includes(tag)) {
        row.store.change({ tags: [...row.tags, tag].slice(0, 50) }, true);
      }
    }

    this.forAllTag.set('');
  }

  protected acceptAll(): void {
    for (const row of this.ready()) {
      if (row.suggested.length > 0) {
        row.store.change({ tags: [...row.tags, ...row.suggested].slice(0, 50) }, true);
      }
    }
  }

  /** One by one, and it goes on after a failure. */
  protected async add(): Promise<void> {
    if (this.isAdding()) {
      return;
    }

    const collection = this.commonCollection();
    const added: string[] = [];

    this.isAdding.set(true);
    this.failed.update((all) => all.filter((one) => this.unanswered().has(one.id)));

    for (const row of this.chosen()) {
      if (await this.addOne(row.id, row.store, row.detail!.file_name, collection)) {
        added.push(row.id);
      }
    }

    this.isAdding.set(false);
    await this.finish(added, collection);
  }

  /** True when it is known to be added. */
  private async addOne(
    importId: string,
    store: DraftStore,
    fileName: string,
    collection: string | null,
  ): Promise<boolean> {
    const notAdded = (reason: string): false => {
      this.note({ id: importId, kind: 'bad', text: `${fileName} wasn’t added. ${reason}` });
      store.load();

      return false;
    };

    if (!(await store.flush())) {
      return notAdded('Its last change isn’t saved.');
    }

    const detail = store.detail()!;
    const review = detail.review;

    if (!review?.can_save) {
      return notAdded('It needs an answer first.');
    }

    const save = this.pending.start<unknown>({
      send: (key) => this.api.add(importId, detail.version, review.outcome_key, key),
    });
    let end = await save.send();

    if (!end) {
      // The look-up by its key has started; wait for its first answer.
      await this.pending.lookUp(save);
      end = save.hasEnded ? await save.ended : null;
    }

    if (end) {
      return this.isAdded(end) || notAdded(end.problem.detail);
    }

    this.unanswered.update((ids) => new Set(ids).add(importId));
    this.note({
      id: importId,
      kind: 'warn',
      text: `No answer about adding ${fileName}. It may have worked.`,
    });
    store.load();

    void save.ended.then(async (later) => {
      this.unanswered.update((ids) => new Set([...ids].filter((id) => id !== importId)));
      this.failed.update((all) => all.filter((one) => one.id !== importId));

      if (this.isAdded(later)) {
        await this.finish([importId], collection);
      } else {
        notAdded(later.problem.detail);
      }
    });

    return false;
  }

  private isAdded(
    end: SaveEnd<unknown>,
  ): end is Extract<SaveEnd<unknown>, { kind: 'done' | 'removed' }> {
    return end.kind === 'done' || end.kind === 'removed';
  }

  private note(failure: Failure): void {
    this.failed.update((all) => [...all.filter((one) => one.id !== failure.id), failure]);
  }

  private async finish(added: string[], collection: string | null): Promise<void> {
    if (added.length === 0) {
      return;
    }

    this.entries.update((all) => all.filter((entry) => !added.includes(entry.id)));
    await this.report(added, collection, this.entries().length === 0);
  }

  private async report(ids: string[], collection: string | null, isDone: boolean): Promise<void> {
    const count = `${ids.length} ${ids.length === 1 ? 'model' : 'models'} added`;
    const words = collection ? `${count} to ${collection}` : count;

    if (isDone) {
      await this.router.navigateByUrl('/');
    }

    const { api, actions, toasts } = this;

    toasts.success(words, {
      action: {
        label: 'Undo',
        run: async () => {
          for (const id of ids) {
            await actions.run({
              doing: 'undoing the add',
              subject: id,
              notDone: 'Couldn’t undo all of it.',
              send: (key) => api.takeBack(id, key),
              done: () => undefined,
            });
          }
        },
      },
    });
  }

  private openStores(): void {
    effect((onCleanup) => {
      const ids = this.ids().split(',').filter(Boolean).slice(0, MOST_TO_REVIEW);
      const entries = untracked(() =>
        ids.map((id) => ({ id, store: new DraftStore(this.api, id) })),
      );

      this.entries.set(entries);
      onCleanup(() => entries.forEach((entry) => entry.store.destroy()));
    });
  }

  private keepFresh(): void {
    const isReading = computed(() =>
      this.rows().some(
        (row) => row.detail?.status === 'waiting' || row.detail?.status === 'checking',
      ),
    );

    effect((onCleanup) => {
      if (!isReading()) {
        return;
      }

      const timer = setInterval(() => {
        for (const { store } of this.entries()) {
          if (!store.hasUnsaved()) {
            store.load();
          }
        }
      }, WHILE_READING_MS);

      onCleanup(() => clearInterval(timer));
    });
  }
}
