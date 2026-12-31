/**
 * The save of a small dialog, as the delete question does it: one key, a look-up when the reply is
 * lost, and nothing sent again while nobody knows (docs/design/D7.md, "Not saved, or no answer").
 */
import {
  ElementRef,
  Injector,
  Signal,
  afterNextRender,
  computed,
  inject,
  signal,
} from '@angular/core';
import { Observable } from 'rxjs';

import { PendingSaves } from '../../../core/saves/pending-saves';
import { SaveEnd, TrackedSave } from '../../../core/saves/tracked-save';
import { SurfaceProblem } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';

/** What the save needs of the dialog's surface. */
interface DialogSurface {
  readonly saving: Signal<boolean>;

  readonly isOpen: Signal<boolean>;

  setSaving(isSaving: boolean): void;

  close(result: true): void;
}

interface DialogSaveOptions {
  /** "Not saved." */
  notDone: string;

  /** While nobody knows, under "No answer. It may have worked." */
  mayBe?: string;

  /** It is stored, also when the dialog is closed by now: read again. */
  done: () => void;
}

/** Call it in the dialog's class. */
export function injectDialogSave(surface: DialogSurface, options: DialogSaveOptions) {
  const pending = inject(PendingSaves);
  const toasts = inject(Toasts);
  const injector = inject(Injector);
  const element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  /** The save that got no answer. */
  const unanswered = signal<TrackedSave<unknown> | null>(null);
  const isChecking = signal(false);
  const refusal = signal<SurfaceProblem | null>(null);

  const problem = computed<SurfaceProblem | null>(() => {
    if (surface.saving()) {
      return null;
    }

    return unanswered()
      ? { title: 'No answer. It may have worked.', text: options.mayBe, tone: 'no-answer' }
      : refusal();
  });

  const settle = (end: SaveEnd<unknown>) => {
    const wasUnanswered = unanswered() !== null;

    unanswered.set(null);

    if (end.kind === 'done' || end.kind === 'removed') {
      options.done();

      if (surface.isOpen()) {
        surface.close(true);
      }
    } else if (!surface.isOpen()) {
      toasts.error(`${options.notDone} ${end.problem.detail}`);
    } else if (end.kind === 'closed' && wasUnanswered) {
      // The server never saw it: simply the question again.
      refusal.set(null);
    } else {
      refusal.set({ title: options.notDone, text: end.problem.detail });
    }
  };

  return {
    unanswered,
    isChecking,
    refusal,
    problem,

    async send(request: (idempotencyKey: string) => Observable<unknown>): Promise<void> {
      const save = pending.start({ send: request });

      void save.ended.then(settle);

      refusal.set(null);
      surface.setSaving(true);

      const end = await save.send();

      surface.setSaving(false);

      if (!end) {
        unanswered.set(save);

        // The button that had the focus has made way for this one.
        afterNextRender(() => element.querySelector<HTMLElement>('[data-check-again]')?.focus(), {
          injector,
        });
      }
    },

    async checkAgain(): Promise<void> {
      const save = unanswered();

      if (!save || isChecking()) {
        return;
      }

      isChecking.set(true);
      await pending.lookUp(save);
      isChecking.set(false);
    },
  };
}
