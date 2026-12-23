import { DOCUMENT } from '@angular/common';
import {
  DestroyRef,
  ElementRef,
  Injector,
  Signal,
  afterNextRender,
  computed,
  inject,
} from '@angular/core';

import { injectSurface } from './open-surface';

/** What the frame of the surface needs to know about an open step. */
export interface SurfaceStepState {
  /** Takes the place of the surface's title. */
  title: string;

  /** What would be lost by going back, as a sentence; null when nothing was typed. */
  sentence: () => string | null;

  discard: () => void;

  close: () => void;
}

export interface SurfaceStepOptions {
  title: string;

  /** "The new collection isn’t saved." once something is typed, else null. */
  sentence: () => string | null;

  /** Empties the step's fields. */
  discard: () => void;
}

export interface SurfaceStep {
  readonly isOpen: Signal<boolean>;

  /**
   * `from` is the button that opens the step, where the focus returns. Name it: not every browser
   * focuses a button that is clicked.
   */
  open(from?: HTMLElement): void;

  /** Cancel: one step back, after asking when something is typed. */
  back(): void;

  /** After the step did what it is for: back without asking. */
  done(): void;
}

/**
 * A step inside a dialog, such as "New collection" inside the list of collections (N29 and
 * docs/design/D0.md, "A step inside a dialog"). It is the same window: the content keeps both parts
 * and hides the one that isn't shown, so that ticks are kept. Escape and Back go one step back,
 * X and a click outside close everything. Call in an injection context of the surface's content.
 *
 * The field that gets the focus in the step carries `data-surface-step-focus`.
 */
export function createSurfaceStep(options: SurfaceStepOptions): SurfaceStep {
  const surface = injectSurface();
  const document = inject(DOCUMENT);
  const injector = inject(Injector);
  const host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
  let openedFrom: HTMLElement | null = null;

  const state: SurfaceStepState = {
    title: options.title,
    sentence: options.sentence,
    discard: options.discard,
    close: () => {
      surface.step.set(null);
      afterNextRender(() => openedFrom?.focus(), { injector });
    },
  };

  const isOpen = computed(() => surface.step() === state);

  inject(DestroyRef).onDestroy(() => surface.step.set(null));

  return {
    isOpen,
    open: (from) => {
      openedFrom = from ?? (document.activeElement as HTMLElement | null);
      options.discard();
      surface.step.set(state);
      afterNextRender(() => host.querySelector<HTMLElement>('[data-surface-step-focus]')?.focus(), {
        injector,
      });
    },
    back: () => {
      if (isOpen()) {
        surface.requestClose('escape');
      }
    },
    done: () => {
      if (isOpen()) {
        state.close();
      }
    },
  };
}
