import type { Signal, Type } from '@angular/core';

/**
 * The floating surfaces of docs/design/D0.md. Below 900 px a menu, popover, list and dialog show
 * as a sheet and a drawer as a full page; the caller doesn't have to care.
 */
export type SurfaceKind = 'menu' | 'popover' | 'list' | 'drawer' | 'dialog';

export interface SurfaceOptions<Data> {
  kind: SurfaceKind;

  /** Names the surface for screen readers; drawers, dialogs and sheets also show it. */
  title: string;

  /** The control that opened it: the anchor, and where the focus returns. */
  origin?: HTMLElement;

  data?: Data;

  /** Pixels; the default follows the kind (menu 260, popover 320, drawer and dialog 480). */
  width?: number;

  /** Deleting and leaving: a click outside does nothing. */
  ignoreOutsideClick?: boolean;

  /**
   * Asked before Escape, X, Cancel, Back or a click outside closes the surface. Return false to
   * keep it open, for example to show "Discard changes?" in place of the buttons.
   */
  canClose?: () => boolean;
}

export interface SurfaceRef<Result> {
  /** Settles when the surface has closed; undefined when it was cancelled. */
  readonly closed: Promise<Result | undefined>;

  readonly isPhone: Signal<boolean>;

  /** While true nothing closes the surface: an answer from the server is on its way. */
  readonly saving: Signal<boolean>;

  setSaving(saving: boolean): void;

  close(result?: Result): void;
}

/** Implemented by the `Surfaces` service in this folder (slice D0-surfaces). */
export interface SurfaceOpener {
  open<Component, Data = undefined, Result = void>(
    component: Type<Component>,
    options: SurfaceOptions<Data>,
  ): SurfaceRef<Result>;
}
