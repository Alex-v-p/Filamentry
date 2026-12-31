import { Signal, computed, inject, signal, untracked } from '@angular/core';

import { ANSWER_LIMIT_MS } from './answer-in-time';
import { untilRouterAnswered } from './surface-history';
import type { SurfaceStepState } from './surface-step';
import {
  CloseGuard,
  CloseReason,
  SurfaceForm,
  SurfaceKind,
  SurfaceOptions,
  SurfaceRef,
} from './surface-types';

/**
 * One surface that is open. The content component injects it (see `injectSurface`) for its data,
 * for closing and for holding back a close while there is something to ask.
 */
export class OpenSurface<Data = unknown, Result = unknown> implements SurfaceRef<Result> {
  readonly kind: SurfaceKind;

  readonly title: string;

  readonly heading: string | null;

  readonly data: Data;

  /** The control that opened it, when the caller named one. */
  readonly origin: HTMLElement | null;

  readonly closed: Promise<Result | undefined>;

  readonly isOpen: Signal<boolean>;

  readonly saving: Signal<boolean>;

  readonly form = computed<SurfaceForm>(() => {
    if (!this.isPhone()) {
      return this.kind;
    }

    return this.kind === 'drawer' ? 'page' : 'sheet';
  });

  /** The page behind it can't be used. A full page leaves the phone tabs usable. */
  readonly isModal = computed(() => ['drawer', 'dialog', 'sheet', 'page'].includes(this.form()));

  /** True while the question whether to discard shows; the frame sets it. */
  readonly asking = signal(false);

  /** The step that is open inside it, set by `createSurfaceStep`. */
  readonly step = signal<SurfaceStepState | null>(null);

  private readonly guards: CloseGuard[] = [];

  private readonly lastSteps: (() => Promise<void>)[] = [];

  private afterAnswer: ((discarded: boolean) => void) | null = null;

  private readonly savingState = signal(false);

  /** Forms that say by themselves how long they are saving. */
  private readonly followed = signal<readonly Signal<boolean>[]>([]);

  private savingTimer: ReturnType<typeof setTimeout> | undefined;

  private readonly openState = signal(true);

  private settle!: (result: Result | undefined) => void;

  constructor(
    private readonly options: SurfaceOptions<Data>,
    readonly isPhone: Signal<boolean>,
    /** Takes the surface off the screen; resolves when the address is in order again. */
    private readonly remove: (surface: OpenSurface<Data, Result>) => Promise<void>,
  ) {
    this.kind = options.kind;
    this.title = options.title;
    this.heading = options.heading ?? null;
    this.data = options.data as Data;
    this.origin = options.origin ?? null;
    this.isOpen = this.openState.asReadonly();
    this.saving = computed(
      () => this.savingState() || this.followed().some((isSaving) => isSaving()),
    );

    this.closed = new Promise((resolve) => {
      this.settle = resolve;
    });
  }

  setSaving(saving: boolean): void {
    clearTimeout(this.savingTimer);
    this.savingState.set(saving);

    if (saving) {
      // The save counts as failed by then, and the surface can close again.
      this.savingTimer = setTimeout(() => this.savingState.set(false), ANSWER_LIMIT_MS);
    }
  }

  followSaving(saving: Signal<boolean>): () => void {
    // Forms are made while the content is drawn, where nothing may depend on this.
    untracked(() => this.followed.update((all) => [...all, saving]));

    return () => untracked(() => this.followed.update((all) => all.filter((s) => s !== saving)));
  }

  /** Closes at once, for example after saving. Escape, X and the like go through `requestClose`. */
  close(result?: Result): void {
    if (!this.isOpen()) {
      return;
    }

    this.openState.set(false);
    clearTimeout(this.savingTimer);

    void this.remove(this).then(async () => {
      await this.takeLastSteps();
      this.settle(result);
    });
  }

  beforeClosed(step: () => Promise<void>): void {
    this.lastSteps.push(step);
  }

  /** Whether closing goes on after it left the screen, see `beforeClosed`. */
  get hasLastSteps(): boolean {
    return this.lastSteps.length > 0;
  }

  /** One that fails is reported and holds up nothing: others wait for `closed`. */
  private async takeLastSteps(): Promise<void> {
    if (!this.hasLastSteps) {
      return;
    }

    // The surface has just taken back its own step in the history, and a step may navigate.
    await untilRouterAnswered();

    for (const step of this.lastSteps) {
      try {
        await step();
      } catch (error) {
        console.error(error);
      }
    }
  }

  /** Closes unless a save is under way or something has to be asked first. Tells if it closed. */
  requestClose(reason: CloseReason = 'cancel'): boolean {
    const mayClose = this.mayClose(reason);

    if (mayClose) {
      this.close();
    }

    return mayClose;
  }

  /** Doesn't close it, but when it may not, the question whether to discard shows. */
  mayClose(reason: CloseReason): boolean {
    if (this.saving() || (reason === 'outside' && this.options.ignoreOutsideClick)) {
      return false;
    }

    // The part that was added last sits deepest, so it is asked first.
    return (
      [...this.guards].reverse().every((guard) => guard(reason)) &&
      (this.options.canClose?.() ?? true)
    );
  }

  /**
   * Calls back once the question is answered, with whether the changes were let go. False when
   * nothing is being asked. A second caller takes the place of the first, which counts as kept.
   */
  whenAnswered(callback: (discarded: boolean) => void): boolean {
    if (!this.asking()) {
      return false;
    }

    this.answered(false);
    this.afterAnswer = callback;

    return true;
  }

  /** For the frame: the question was answered, or the surface went away without one. */
  answered(discarded: boolean): void {
    const callback = this.afterAnswer;

    this.afterAnswer = null;
    callback?.(discarded);
  }

  /** Adds a question before closing. Returns the function that takes it away. */
  guardClose(guard: CloseGuard): () => void {
    this.guards.push(guard);

    return () => {
      const index = this.guards.indexOf(guard);

      if (index >= 0) {
        this.guards.splice(index, 1);
      }
    };
  }
}

/** The surface around the calling component. Call in an injection context. */
export function injectSurface<Data = unknown, Result = unknown>(): OpenSurface<Data, Result> {
  return inject<OpenSurface<Data, Result>>(OpenSurface);
}
