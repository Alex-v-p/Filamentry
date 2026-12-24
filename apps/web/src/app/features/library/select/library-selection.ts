/**
 * Which models of the open list are ticked: board G47. Provided by the library page; tiles, rows
 * and the bar read the same one. Built further by the organise slice.
 */
import { Injectable, inject } from '@angular/core';

import { createSelection } from '../../../shared/ui/lists/selection';
import { LibraryAddress } from '../data/library-address';
import { catalogueQuery } from '../data/library-query';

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

  readonly selecting = this.selection.selecting;

  readonly ids = this.selection.ids;

  readonly count = this.selection.count;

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

  selectAll(modelIds: readonly string[]): void {
    this.selection.selectAll(modelIds);
  }

  end(): void {
    this.selection.end();
  }
}
