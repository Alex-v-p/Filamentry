import { Signal, computed, inject, signal } from '@angular/core';

import {
  CloseGuard,
  CloseReason,
  SurfaceForm,
  SurfaceKind,
  SurfaceOptions,
  SurfaceRef,
} from './surface-types';

/** After this long without an answer a save counts as failed and the surface can close again. */
export const SAVING_BLOCKS_FOR_MS = 15_000;

/**
 * One surface that is open. The content component injects it (see `injectSurface`) for its data,
 * for closing and for holding back a close while there is something to ask.
 */
export class OpenSurface<Data = unknown, Result = unknown> implements SurfaceRef<Result> {
  readonly kind: SurfaceKind;

  readonly title: string;

  readonly data: Data;

  /** The control that opened it, when the caller named one. */
  readonly origin: HTMLElement | null;

  readonly closed: Promise<Result | undefined>;

  readonly saving: Signal<boolean>;

  readonly form = computed<SurfaceForm>(() => {
    if (!this.isPhone()) {
      return this.kind;
    }

    return this.kind === 'drawer' ? 'page' : 'sheet';
  });

  /** The page behind it can't be used. A full page leaves the phone tabs usable. */
  readonly isModal = computed(() => ['drawer', 'dialog', 'sheet', 'page'].includes(this.form()));

  private readonly guards: CloseGuard[] = [];

  private readonly savingState = signal(false);

  private savingTimer: ReturnType<typeof setTimeout> | undefined;

  private isClosed = false;

  private settle!: (result: Result | undefined) => void;

  constructor(
    private readonly options: SurfaceOptions<Data>,
    readonly isPhone: Signal<boolean>,
    /** Takes the surface off the screen; resolves when the address is in order again. */
    private readonly remove: (surface: OpenSurface<Data, Result>) => Promise<void>,
  ) {
    this.kind = options.kind;
    this.title = options.title;
    this.data = options.data as Data;
    this.origin = options.origin ?? null;
    this.saving = this.savingState.asReadonly();

    this.closed = new Promise((resolve) => {
      this.settle = resolve;
    });
  }

  setSaving(saving: boolean): void {
    clearTimeout(this.savingTimer);
    this.savingState.set(saving);

    if (saving) {
      this.savingTimer = setTimeout(() => this.savingState.set(false), SAVING_BLOCKS_FOR_MS);
    }
  }

  /** Closes at once, for example after saving. Escape, X and the like go through `requestClose`. */
  close(result?: Result): void {
    if (this.isClosed) {
      return;
    }

    this.isClosed = true;
    clearTimeout(this.savingTimer);

    void this.remove(this).then(() => this.settle(result));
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
