/**
 * The save of a dialog that keeps what was typed (D0, "The server says no, or doesn't answer"): the
 * reason stands in the dialog, and without an answer nothing claims that nothing was saved. Create
 * it in an injection context of the dialog.
 */
import { Signal, computed, inject, signal } from '@angular/core';
import type { Observable } from 'rxjs';

import { PendingSaves } from '../../../core/saves/pending-saves';
import type { SaveEnd, TrackedSave } from '../../../core/saves/tracked-save';
import { injectSurface, type SurfaceProblem } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';

export interface DialogSaveWords<Saved> {
  /** "Nothing was saved", the title when the server says no. */
  refused: string;
  /** Said instead, when the dialog is gone already. */
  refusedLater: string;
  send: (idempotencyKey: string) => Observable<Saved>;
  readSaved?: (result: unknown) => Observable<Saved | null>;
  done: (saved: Saved | null) => void;
}

export interface DialogSave {
  readonly unanswered: Signal<boolean>;
  readonly problem: Signal<SurfaceProblem | null>;
  run<Saved>(words: DialogSaveWords<Saved>): Promise<void>;
  checkAgain(): Promise<void>;
}

export function createDialogSave(): DialogSave {
  const surface = injectSurface<unknown>();
  const pending = inject(PendingSaves);
  const toasts = inject(Toasts);
  const waiting = signal<TrackedSave<unknown> | null>(null);
  const refusal = signal<{ title: string; text: string } | null>(null);

  const problem = computed<SurfaceProblem | null>(() => {
    if (surface.saving()) {
      return null;
    }

    if (waiting()) {
      return {
        title: 'No answer. It may have worked.',
        text: 'Filamentry looks it up as soon as the server answers.',
        tone: 'no-answer',
      };
    }

    return refusal();
  });

  return {
    unanswered: computed(() => waiting() !== null),
    problem,

    async run<Saved>(words: DialogSaveWords<Saved>) {
      if (surface.saving() || waiting()) {
        return;
      }

      const save = pending.start<Saved>({
        send: words.send,
        readSaved: words.readSaved as never,
      });

      void save.ended.then((end: SaveEnd<Saved>) => {
        const isOpen = surface.isOpen();

        waiting.set(null);

        if (end.kind === 'done' || end.kind === 'removed') {
          surface.close();
          words.done(end.kind === 'done' ? end.saved : null);
        } else if (isOpen) {
          refusal.set({ title: words.refused, text: end.problem.detail });
        } else {
          toasts.error(`${words.refusedLater} ${end.problem.detail}`);
        }
      });

      refusal.set(null);
      surface.setSaving(true);

      const end = await save.send();

      surface.setSaving(false);

      if (!end) {
        waiting.set(save as TrackedSave<unknown>);
      }
    },

    async checkAgain() {
      const save = waiting();

      if (save) {
        await pending.lookUp(save);
      }
    },
  };
}
