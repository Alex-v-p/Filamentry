import { Injectable, inject, signal, untracked } from '@angular/core';

import { ApiProblem } from '../../../core/api/problem';
import { PendingSaves, UnsavedThing } from '../../../core/saves/pending-saves';
import { ItemRef, itemKey } from '../../../core/saves/typed-text';
import { SurfaceRef } from '../surface/surface-types';
import { Surfaces } from '../surface/surfaces';
import { GoneItemData, GoneItemDialog } from './gone-item-dialog';

/**
 * Records that the server said are deleted, and the dialog that then takes the place of the form
 * (docs/design/D0.md, "Open again" when the item is gone).
 *
 * For a page or drawer that reads one record before showing its form:
 *
 *  1. Its form names the record: `createEditForm({ item: { noun: 'model', id }, … })`.
 *  2. When opening the record fails, it calls `report` with the same `item` and the failure, and
 *     shows its own "not here" state as usual.
 *  3. When a later read of it fails, such as a background refresh, it calls `noteDeleted` instead:
 *     "Open again" then shows the dialog, and a closed dialog doesn't come back by itself.
 *
 * Pass only what reading the record itself failed with (its own GET). A preview, a part of it or
 * another related read can answer "not found" while the record is still there.
 */
@Injectable({ providedIn: 'root' })
export class GoneItems {
  private readonly pending = inject(PendingSaves);

  private readonly surfaces = inject(Surfaces);

  private readonly deleted = new Set<string>();

  /** The dialog asked for per record: it can still be waiting for the surface in its way. */
  private readonly dialogs = new Map<string, SurfaceRef<void>>();

  private readonly shown = signal<ReadonlySet<string>>(new Set());

  /**
   * Call with what opening the record failed with. True when the dialog comes: only when the record
   * is deleted and something typed for it isn't saved.
   */
  report(item: ItemRef, failure: unknown): boolean {
    return this.noteDeleted(item, failure) && untracked(() => this.show(item));
  }

  /**
   * Remembers for "Open again" that the record is deleted, and shows nothing. True only when the
   * server itself says that there is no such record: no connection, a sign-in that is needed and
   * every other error change nothing.
   */
  noteDeleted(item: ItemRef, failure: unknown): boolean {
    const { kind, status, code } = ApiProblem.from(failure);

    if (kind !== 'problem' || status !== 404 || code !== 'not_found') {
      return false;
    }

    this.deleted.add(itemKey(item));

    return true;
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

    // One that just closed may still be on its way out, and doesn't count.
    if (!this.dialogs.get(key)?.isOpen()) {
      this.dialogs.set(key, this.open(item, key));
    }

    return true;
  }

  private open(item: ItemRef, key: string): SurfaceRef<void> {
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

    return this.surfaces.open<GoneItemDialog, GoneItemData>(GoneItemDialog, {
      kind: 'dialog',
      title: `This ${item.noun} isn’t here any more`,
      data: { item, showing },
    });
  }
}
