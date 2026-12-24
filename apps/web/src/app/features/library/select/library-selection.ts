/**
 * Which models of the open list are ticked: board G47. Provided by the library page; tiles, rows
 * and the bar read the same one. Built further by the organise slice.
 */
import { Injectable, inject } from '@angular/core';

import { Selection, createSelection } from '../../../shared/ui/lists/selection';
import { LibraryAddress } from '../data/library-address';
import { catalogueQuery } from '../data/library-query';
import type { SelectableModel } from './selected-models';

/** "Select all" takes at most this many (D1, "Selecting"). */
export const MOST_SELECTED = 500;

@Injectable()
export class LibrarySelection {
  private readonly address = inject(LibraryAddress);

  /** Another search, filter or list ends it; "Show 24 more" and sorting don't. */
  private readonly selection = createSelection({
    query: () => {
      const question = this.address.question();

      if (!question) {
        return '';
      }

      const { sort, reverse, ...narrowing } = catalogueQuery(question);

      return JSON.stringify(narrowing);
    },
  });

  /** Models that "Select all" read and the page doesn't show, for their names and tags. */
  private readonly read = new Map<string, SelectableModel>();

  readonly selecting = this.selection.selecting;

  readonly ids = this.selection.ids;

  readonly count = this.selection.count;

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
    for (const model of models) {
      this.read.set(model.id, model);
    }

    this.selection.selectAll(modelIds.slice(0, MOST_SELECTED));
  }

  /** "Select none": the ticks go, selecting goes on. */
  selectNone(): void {
    this.selection.selectAll([]);
  }

  /** What "Select all" read about a model; null for one it didn't. */
  readModel(modelId: string): SelectableModel | null {
    return this.read.get(modelId) ?? null;
  }

  /** Archived models leave the selection; the others stay ticked. */
  drop(modelIds: readonly string[]): void {
    this.selection.finishAction([], modelIds);
  }

  end(): void {
    this.selection.end();
  }
}
