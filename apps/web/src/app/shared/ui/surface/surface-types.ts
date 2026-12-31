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

  /** What a surface with `[heading]` in its frame shows as its title instead. */
  heading?: string;

  /** The control that opened it: the anchor, and where the focus returns. */
  origin?: HTMLElement;

  data?: Data;

  /** Pixels; the default follows the kind (menu 260, popover 320, drawer and dialog 480). */
  width?: number;

  /**
   * Drawers only: the query parameters that belong to the open drawer, such as `{ weigh: '12' }`.
   * They stand in the address while it is open, so that Back, reload and a copied link work.
   */
  address?: Readonly<Record<string, string>>;

  /**
   * A calendar that belongs to a field: it lies on top of the surface that holds the field, as a
   * pick list does.
   */
  belongsToField?: boolean;

  /**
   * Leaves the drawer, popover or dialog below it open, with everything typed in it. Only for a
   * dialog that has to come in between, such as signing in again over a half-filled form.
   */
  keepsBelow?: boolean;

  /**
   * For a question that a late answer of the server brings, and that nothing asks a second time.
   * It is never dropped: when a surface that is saving or has unsaved changes doesn't make room, or
   * another such question is open, it waits until that one has closed. Signing out ends the wait.
   */
  waitsForRoom?: boolean;

  /** Deleting and leaving: a click outside does nothing. */
  ignoreOutsideClick?: boolean;

  /**
   * Asked before Escape, X, Cancel, Back or a click outside closes the surface. Return false to
   * keep it open, for example to show "Discard changes?" in place of the buttons.
   */
  canClose?: () => boolean;
}

export interface SurfaceRef<Result> {
  /**
   * Settles when the surface has closed; undefined when it was cancelled. Also undefined when it
   * never opened, because the surface that was open is saving or has unsaved changes to ask about
   * (see `waitsForRoom`).
   */
  readonly closed: Promise<Result | undefined>;

  /** False as soon as it is off the screen; `closed` settles a moment later. */
  readonly isOpen: Signal<boolean>;

  readonly isPhone: Signal<boolean>;

  /** While true nothing closes the surface: an answer from the server is on its way. */
  readonly saving: Signal<boolean>;

  /** Lets go by itself after 15 s without an answer. */
  setSaving(saving: boolean): void;

  /**
   * For a save that has a limit of its own, such as an upload: the surface is saving for as long as
   * this says so. Returns the function that ends it.
   */
  followSaving(saving: Signal<boolean>): () => void;

  close(result?: Result): void;

  /**
   * For a step that still belongs to closing, such as leaving the address that named a drawer.
   * `closed` settles after it, so that a window opened then stays through that address change.
   */
  beforeClosed(step: () => Promise<void>): void;
}

/**
 * How a surface shows itself now: its own kind on a wide window, a sheet or a full page below
 * 900 px.
 */
export type SurfaceForm = SurfaceKind | 'sheet' | 'page';

/**
 * Who asks for closing. X, Cancel and dragging a sheet down are all `cancel`; `replaced` is another
 * surface that wants to open.
 */
export type CloseReason = 'escape' | 'outside' | 'back' | 'cancel' | 'replaced';

/** Return false to keep the surface open. */
export type CloseGuard = (reason: CloseReason) => boolean;

/** Implemented by the `Surfaces` service in this folder. */
export interface SurfaceOpener {
  open<Component, Data = undefined, Result = void>(
    component: Type<Component>,
    options: SurfaceOptions<Data>,
  ): SurfaceRef<Result>;
}
