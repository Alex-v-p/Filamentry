import { Component, computed, signal } from '@angular/core';

import { injectSurface } from './open-surface';
import { SurfaceFrame, SurfaceMain, SurfaceOther, SurfaceProblem } from './surface-frame';
import { SurfaceOpener, SurfaceRef } from './surface-types';

const NAMES_SHOWN = 5;

/** A save without an answer counts as failed, and the surface can be used again. */
const NO_ANSWER_AFTER_MS = 15_000;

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
  imports: [SurfaceFrame, SurfaceMain, SurfaceOther],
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
        surfaceOther
        type="button"
        class="btn"
        data-surface-focus
        [attr.aria-disabled]="surface.saving() || null"
        (click)="surface.requestClose()"
      >
        {{ surface.data.keep }}
      </button>

      <button
        surfaceMain
        type="button"
        class="btn danger"
        [class]="surface.saving() ? 'is-busy cursor-default border-bad bg-bad text-surface' : ''"
        [attr.aria-disabled]="surface.saving() || null"
        [attr.aria-busy]="surface.saving() || null"
        (click)="delete()"
      >
        <!-- Both texts share one cell, so that the button keeps its width. -->
        <span class="grid place-items-center">
          <span class="col-start-1 row-start-1" [class.invisible]="surface.saving()">
            {{ surface.data.delete }}
          </span>

          @if (surface.saving()) {
            <span class="row g8 col-start-1 row-start-1">
              <span class="spin" aria-hidden="true"></span>
              Deleting
            </span>
          }
        </span>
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

class NoAnswer extends Error {}

async function answerInTime(request: Promise<unknown>): Promise<void> {
  let timer: ReturnType<typeof setTimeout> | undefined;

  const limit = new Promise<never>((_, reject) => {
    timer = setTimeout(() => reject(new NoAnswer()), NO_ANSWER_AFTER_MS);
  });

  try {
    await Promise.race([request, limit]);
  } finally {
    clearTimeout(timer);
  }
}
