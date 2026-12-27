/**
 * What outlives the drawer: its choices while another form (weigh, add a spool, confirm) takes its
 * place, and a save of which the outcome isn't known yet.
 */
import { Injectable } from '@angular/core';

import type { SaveEnd, TrackedSave } from '../../../core/saves/tracked-save';
import type { Choices } from './print-choices';
import type { PrintAgain } from './print-types';

/** The figures that were on screen when the owner started typing. */
export interface TypedAgainst {
  revision: string;

  basis: string;
}

export interface Kept {
  choices: Choices;

  started: Choices;

  typedAgainst: TypedAgainst | null;
}

/** "Add to plan" or "Save figures", from the moment it is sent until its outcome is known. */
export interface UnsettledSave {
  action: 'add' | 'figures';

  /** It holds the key, and `PendingSaves` looks it up. */
  save: TrackedSave<unknown>;

  /** What was on screen when it was sent, to show the same when the drawer is opened again. */
  shown: Kept & { answer: PrintAgain };

  /** Says how it ended. The newest drawer that shows it sets this. */
  tell: (end: SaveEnd<unknown>) => boolean;

  /** What `tell` answered: whether all that was asked is saved. */
  outcome: Promise<boolean>;
}

@Injectable({ providedIn: 'root' })
export class PrintMemory {
  private readonly kept = new Map<string, Kept>();

  private readonly unsettled = new Map<string, UnsettledSave>();

  /** One per model: while its outcome is unknown, the drawer sends no other. */
  hold(modelId: string, sent: Omit<UnsettledSave, 'outcome'>): UnsettledSave {
    const held = sent as UnsettledSave;

    held.outcome = held.save.ended.then((end) => {
      this.unsettled.delete(modelId);

      return held.tell(end);
    });
    this.unsettled.set(modelId, held);

    return held;
  }

  unsettledOf(modelId: string): UnsettledSave | null {
    const held = this.unsettled.get(modelId) ?? null;

    // Forgotten with the sign-out: nobody looks it up any more.
    return held?.save.isForgotten ? null : held;
  }

  keep(modelId: string, value: Kept): void {
    this.kept.set(modelId, value);
  }

  /** Only once: a drawer that is opened later starts anew. */
  take(modelId: string): Kept | null {
    const value = this.kept.get(modelId) ?? null;

    this.kept.delete(modelId);

    return value;
  }
}
