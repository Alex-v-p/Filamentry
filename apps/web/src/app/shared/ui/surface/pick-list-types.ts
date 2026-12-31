import { IconName } from '../icon/icons';

/** The picture in front of an option. The text beside it always says the same. */
export type PickPicture =
  | { kind: 'spool'; colour: string | null; netGrams: number | null; fullGrams?: number }
  | { kind: 'dot'; colour: string | null }
  | { kind: 'icon'; name: IconName };

export interface PickOption<Value> {
  value: Value;

  text: string;

  /** Second line, such as "158 g left, measured". */
  detail?: string;

  /** Why it can't be chosen: takes the place of the second line. It can still get the focus. */
  unavailable?: string;

  /** Options of one group follow each other; the title stands above the first. */
  group?: string;

  picture?: PickPicture;
}

export type PickListState<Value> =
  /** `overdue` is what it says without an answer after 30 s; the default is "The list didn't load". */
  | { status: 'loading'; overdue?: string }
  /** For example "The spools didn't load". */
  | { status: 'failed'; text: string }
  | { status: 'ready'; options: readonly PickOption<Value>[] };

/**
 * A last row under the list, also when options stand above it: "No spool of your own fits." /
 * "The sample spools aren’t offered." with "Add spool" (P12.29).
 */
export interface PickListClosing {
  text: string;

  detail: string;

  actionLabel: string;

  /** Runs after the list has closed. */
  run: () => void;
}

/** Offers to add what was typed, only where that makes sense (P2.8). */
export interface PickListCreate {
  /** 'No collection called “garden”' */
  nothingFound: (typed: string) => string;

  /** 'Create “garden”' */
  label: (typed: string) => string;
}
