import { Type } from '@angular/core';
import { Observable } from 'rxjs';

import { IconName } from '../icon/icons';

export interface MenuItem {
  text: string;

  /** Second line, such as "You can undo this". */
  hint?: string;

  /** At the end of the line, such as how many there are. */
  aside?: string;

  /** The key that does the same, at the end of the line. */
  key?: string;

  icon?: IconName;

  /** For deleting. */
  danger?: boolean;

  /**
   * Why it can't be used now. It stays visible and can get the focus, but does nothing. `true` when
   * the group title above it gives the reason for several items at once (P17.11).
   */
  unavailable?: string | true;

  /** For a menu with one choice: the current one is `true`, the others are `false`. */
  chosen?: boolean;

  /** An address in the app. The menu closes first. */
  link?: string;

  /** Runs after the menu has closed and the focus is back on its button. */
  run?: () => void;

  /** Opens in the same place, with a way back. */
  step?: MenuStep;
}

/** A group title goes for the items up to the next title or separator. */
export type MenuEntry = MenuItem | { group: string } | 'separator';

export type MenuStep = MenuTickStep | MenuContentStep;

/**
 * A list of tick boxes inside a menu. Every tick is saved at once. A save that is refused after the
 * step was left is reported in a toast with Try again.
 *
 * Keep the same object between openings: a save that is still under way then shows when the step is
 * opened again.
 */
export interface MenuTickStep {
  title: string;

  /** Reads signals, so that a new item appears while the step is open. */
  ticks: () => readonly MenuTick[];

  /**
   * Fails with the `ApiProblem` of the request. When the server said no the tick goes back; without
   * an answer it stays until the key is looked up.
   */
  save: (
    id: string,
    checked: boolean,
    idempotencyKey: string,
  ) => Promise<unknown> | Observable<unknown>;

  /**
   * What didn't happen, such as "Workshop isn’t changed.". The reason follows it, under the row and
   * in the toast once the step was left.
   */
  failed: (tick: MenuTick, checked: boolean) => string;

  /** Under the line, such as "New collection". */
  actions?: readonly MenuItem[];
}

/**
 * Fields and buttons inside a menu, such as "Choose dates" (P2.3). The component has its own
 * buttons, closes the menu with `injectSurface().close()`, and may open a pick list or calendar on
 * top from one of its fields.
 */
export interface MenuContentStep {
  title: string;

  content: Type<unknown>;

  inputs?: Record<string, unknown>;
}

export interface MenuTick {
  id: string;
  text: string;
  hint?: string;
  checked: boolean;
}
