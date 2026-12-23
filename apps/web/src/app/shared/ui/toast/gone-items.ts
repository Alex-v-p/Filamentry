import { Injectable, inject, signal, untracked } from '@angular/core';

import { ApiProblem } from '../../../core/api/problem';
import { PendingSaves, UnsavedThing } from '../../../core/saves/pending-saves';
import { ItemRef, itemKey } from '../../../core/saves/typed-text';
import { Surfaces } from '../surface/surfaces';
import { GoneItemData, GoneItemDialog } from './gone-item-dialog';

/**
 * Records that the server said are deleted, and the dialog that then takes the place of the form
 * (docs/design/D0.md, "Open again" when the item is gone).
 *
 * For a page or drawer that reads one record before showing its form:
 *
 *  1. Its form names the record: `createEditForm({ item: { noun: 'model', id }, … })`.
 *  2. When reading the record fails, it calls `report` with the same `item` and the failure, and
 *     shows its own "not here" state as usual. Only when opening it, not on a background refresh,
 *     or a closed dialog would come back by itself.
 */
@Injectable({ providedIn: 'root' })
export class GoneItems {
  private readonly pending = inject(PendingSaves);

  private readonly surfaces = inject(Surfaces);

  private readonly deleted = new Set<string>();

  /** Asked for and not closed yet: it can wait for the surface in its way. */
  private readonly asked = new Set<string>();

  private readonly shown = signal<ReadonlySet<string>>(new Set());

  /**
   * Call with what reading the record failed with. True when the dialog comes: only when the server
   * itself says that there is no such record, and something typed for it isn't saved. No
   * connection, a sign-in that is needed and every other error change nothing.
   */
  report(item: ItemRef, failure: unknown): boolean {
    const { kind, status, code } = ApiProblem.from(failure);

    if (kind !== 'problem' || status !== 404 || code !== 'not_found') {
      return false;
    }

    this.deleted.add(itemKey(item));

    return untracked(() => this.show(item));
  }

  /**
   * "Open again". A page that already says the record is gone wouldn't read it a second time, so
   * what the server said before is remembered.
   */
  openAgain(thing: UnsavedThing): void {
    const { item } = thing;

    if (!item || !this.deleted.has(itemKey(item)) || !this.show(item)) {
      thing.reopen();
    }
  }

  /** Whether the dialog on the screen shows this one. */
  isShowing({ item }: UnsavedThing): boolean {
    return !!item && this.shown().has(itemKey(item));
  }

  /** False when nothing typed for it is left. */
  private show(item: ItemRef): boolean {
    const key = itemKey(item);
    const hasTyped = this.pending
      .unsaved()
      .some((thing) => thing.item && itemKey(thing.item) === key);

    if (!hasTyped) {
      return false;
    }

    if (!this.asked.has(key)) {
      this.asked.add(key);
      void this.open(item, key).then(() => this.asked.delete(key));
    }

    return true;
  }

  private async open(item: ItemRef, key: string): Promise<void> {
    const showing = (isShowing: boolean) =>
      this.shown.update((keys) => {
        const next = new Set(keys);

        if (isShowing) {
          next.add(key);
        } else {
          next.delete(key);
        }

        return next;
      });

    await this.surfaces.open<GoneItemDialog, GoneItemData>(GoneItemDialog, {
      kind: 'dialog',
      title: `This ${item.noun} isn’t here any more`,
      data: { item, showing },
    }).closed;
  }
}
