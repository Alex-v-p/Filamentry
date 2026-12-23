import { Component, computed, signal } from '@angular/core';

import { Button } from '../button/button';
import { NoAnswer, answerInTime } from './answer-in-time';
import { injectSurface } from './open-surface';
import { SurfaceFrame, SurfaceMain, SurfaceOther, SurfaceProblem } from './surface-frame';
import { SurfaceOpener, SurfaceRef } from './surface-types';

const NAMES_SHOWN = 5;

const NO_ANSWER: SurfaceProblem = {
  title: 'Nothing was deleted',
  text: 'Filamentry didn’t answer.',
};

export interface DeleteOptions {
  /** "Delete 3 files?" */
  title: string;

  /** What goes: up to 5 are shown, then "and 3 more". */
  names: readonly string[];

  /** What stays, and that it can't be undone. */
  consequence: string;

  /** "Keep files" */
  keep: string;

  /** "Delete 3 files" */
  delete: string;

  /** Rejects when nothing was deleted. */
  run: () => Promise<unknown>;

  /** Other words for a refusal than that there was no answer. */
  describeFailure?: (error: unknown) => SurfaceProblem;

  origin?: HTMLElement;
}

@Component({
  selector: 'app-confirm-delete',
  imports: [Button, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame [problem]="problem()">
      @if (names.length) {
        <ul class="col g4">
          @for (name of names; track $index) {
            <li class="break-words">{{ name }}</li>
          }

          @if (moreCount > 0) {
            <li>and {{ moreCount }} more</li>
          }
        </ul>
      }

      <p class="m">{{ surface.data.consequence }}</p>

      <button
        appButton
        surfaceOther
        data-surface-focus
        [unavailable]="surface.saving()"
        (click)="surface.requestClose()"
      >
        {{ surface.data.keep }}
      </button>

      <button
        appButton
        surfaceMain
        kind="danger"
        busyText="Deleting"
        [saving]="surface.saving()"
        (click)="delete()"
      >
        {{ surface.data.delete }}
      </button>
    </app-surface-frame>
  `,
})
class ConfirmDelete {
  protected readonly surface = injectSurface<DeleteOptions, true>();

  protected readonly names = this.surface.data.names.slice(0, NAMES_SHOWN);

  protected readonly moreCount = this.surface.data.names.length - this.names.length;

  protected readonly problem = computed(() => (this.surface.saving() ? null : this.failure()));

  private readonly failure = signal<SurfaceProblem | null>(null);

  protected async delete(): Promise<void> {
    if (this.surface.saving()) {
      return;
    }

    this.surface.setSaving(true);

    try {
      await answerInTime(this.surface.data.run());
      this.surface.close(true);
    } catch (error) {
      const describe = this.surface.data.describeFailure;

      this.failure.set(error instanceof NoAnswer || !describe ? NO_ANSWER : describe(error));
      this.surface.setSaving(false);
    }
  }
}

/**
 * Asks before something is deleted for good; never for what can be undone. The focus starts on
 * Keep and a click outside does nothing. Closes with `true` once it is deleted.
 */
export function confirmDelete(surfaces: SurfaceOpener, options: DeleteOptions): SurfaceRef<true> {
  return surfaces.open<ConfirmDelete, DeleteOptions, true>(ConfirmDelete, {
    kind: 'dialog',
    title: options.title,
    origin: options.origin,
    data: options,
    ignoreOutsideClick: true,
  });
}
