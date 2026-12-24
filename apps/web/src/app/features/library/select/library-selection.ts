/**
 * Which models of the open list are ticked: board G47. Provided by the library page; tiles, rows
 * and the bar read the same one. Built further by the organise slice.
 */
import { Injectable, computed, effect, inject, signal, untracked } from '@angular/core';

import { Selection, createSelection } from '../../../shared/ui/lists/selection';
import { LibraryAddress } from '../data/library-address';
import { catalogueQuery } from '../data/library-query';
import { LibraryChanges } from '../tags/library-changes';
import type { SelectableModel } from './selected-models';

/** "Select all" takes at most this many (D1, "Selecting"). */
export const MOST_SELECTED = 500;

@Injectable()
export class LibrarySelection {
  private readonly address = inject(LibraryAddress);

  private readonly changes = inject(LibraryChanges);

  /** The list, search and filters as one text; empty while a saved search still loads. */
  private readonly query = computed(() => {
    const question = this.address.question();

    if (!question) {
      return '';
    }

    const { sort, reverse, ...narrowing } = catalogueQuery(question);

    return JSON.stringify(narrowing);
  });

  private readonly selection = createSelection({ query: () => this.query() });

  /**
   * Models that the page doesn't show, for their names, stars and tags. `revision` is that of the
   * library when they were read: after a change they are out of date.
   */
  private readonly read = signal({
    revision: 0,
    models: new Map<string, SelectableModel>(),
  });

  readonly selecting = this.selection.selecting;

  readonly ids = this.selection.ids;

  readonly count = this.selection.count;

  constructor() {
    effect(() => {
      const gone = this.changes.gone();

      if (gone.length > 0) {
        untracked(() => this.drop(gone));
      }
    });

    let previous = '';

    // Another search, filter or list ends selecting; "Show 24 more" and sorting don't.
    effect(() => {
      const query = this.query();

      if (!query) {
        return;
      }

      if (previous && query !== previous) {
        untracked(() => this.selection.end());
      }

      previous = query;
    });
  }

  /** For the shared bar, which shows the count and ends selecting. */
  asSelection(): Selection {
    return this.selection;
  }

  isSelected(modelId: string): boolean {
    return this.selection.ids().has(modelId);
  }

  start(): void {
    this.selection.start();
  }

  /** With `range`, also everything between this tick and the one before. */
  toggle(modelId: string, listedIds: readonly string[], range = false): void {
    this.selection.start();
    this.selection.toggle(modelId, listedIds, range);
  }

  selectAll(modelIds: readonly string[], models: readonly SelectableModel[] = []): void {
    this.remember(models);
    this.selection.selectAll(modelIds.slice(0, MOST_SELECTED));
  }

  /** "Select none": the ticks go, selecting goes on. */
  selectNone(): void {
    this.selection.selectAll([]);
  }

  /** Keeps what was just read about models. */
  remember(models: readonly SelectableModel[]): void {
    const revision = this.changes.revision();
    const before = untracked(this.read);
    const known = new Map(before.revision === revision ? before.models : []);

    for (const model of models) {
      known.set(model.id, model);
    }

    this.read.set({ revision, models: known });
  }

  /** Null for a model that wasn't read, or not since the last change. */
  readModel(modelId: string): SelectableModel | null {
    const { revision, models } = this.read();

    return revision === this.changes.revision() ? (models.get(modelId) ?? null) : null;
  }

  /** Archived models leave the selection; the others stay ticked. */
  drop(modelIds: readonly string[]): void {
    this.selection.finishAction([], modelIds);
  }

  end(): void {
    this.selection.end();
  }
}
