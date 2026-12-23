import { IconName } from '../icon/icons';

export interface MenuItem {
  text: string;

  /** Second line, such as "You can undo this". */
  hint?: string;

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

export type MenuEntry = MenuItem | { group: string } | 'separator';

/** A list of tick boxes inside a menu (P2.3). Every tick is saved at once. */
export interface MenuStep {
  title: string;

  /** Reads signals, so that a new item appears while the step is open. */
  ticks: () => readonly MenuTick[];

  /** Rejects when it didn't work: the tick goes back. */
  save: (id: string, checked: boolean) => Promise<unknown>;

  /** The words under a row that didn't save. */
  failed: (tick: MenuTick, checked: boolean) => string;

  /** Under the line, such as "New collection". */
  actions?: readonly MenuItem[];
}

export interface MenuTick {
  id: string;
  text: string;
  hint?: string;
  checked: boolean;
}
