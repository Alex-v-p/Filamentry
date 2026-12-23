import { Injectable, computed, effect, inject, untracked } from '@angular/core';

import { SessionStore } from '../../../core/auth/session-store';
import { PendingSaves, UnsavedThing } from '../../../core/saves/pending-saves';
import { Surfaces } from '../surface/surfaces';
import { askToDiscard, notSavedSentence, openNotSavedList } from './not-saved-dialog';
import { Toasts } from './toasts';

/**
 * Keeps a toast in view while something typed isn't saved and its form is closed (P8.14). The app
 * makes one at the start.
 */
@Injectable({ providedIn: 'root' })
export class UnsavedToast {
  private readonly pending = inject(PendingSaves);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  private readonly session = inject(SessionStore);

  /** Not on the sign-in page: it names what was typed, and its form can't open there. */
  private readonly things = computed(
    () => {
      const state = this.session.state();
      const isSignedOut = state === 'signed_out' || state === 'setup_required';

      return isSignedOut ? [] : this.pending.unsaved();
    },
    { equal: haveSameThings },
  );

  constructor() {
    effect(() => {
      this.things();
      untracked(() => this.show());
    });
  }

  private show(): void {
    const things = this.things();

    if (things.length === 0) {
      this.toasts.setUnsaved(null);
      return;
    }

    const [first] = things;
    const isOne = things.length === 1;

    this.toasts.setUnsaved({
      text: isOne ? notSavedSentence(things) : `${things.length} things aren’t saved.`,
      action: {
        label: isOne ? 'Open again' : 'Show',
        staysOpen: true,
        run: () => (isOne ? first.reopen() : openNotSavedList(this.surfaces)),
      },
      askToClose: () => void this.askToClose(),
    });
  }

  private async askToClose(): Promise<void> {
    const named = this.things();

    if (await askToDiscard(this.surfaces, named)) {
      this.pending.discardUnsaved(named);
    }
  }
}

function haveSameThings(first: readonly UnsavedThing[], second: readonly UnsavedThing[]): boolean {
  return first.length === second.length && first.every((thing, index) => thing === second[index]);
}
