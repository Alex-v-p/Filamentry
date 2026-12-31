/**
 * What the Compare page needs to know (docs/design/D2.md, "Compare"). The server works out the rows
 * and the differences, as codes and numbers; `compare-words.ts` makes the sentences.
 *
 * ASSUMPTION(compare-contract): `GET /catalogue/compare` isn't there yet. The page that loads it
 * turns its answer into this.
 */

import type { ModelViewSource } from '../viewer/view-source';

export type FitStatus = 'fits' | 'poor_fit' | 'print_failed' | 'not_checked';

export type PrintResult =
  'printed_fits' | 'printed_poor_fit' | 'good' | 'print_failed' | 'not_checked';

/** Where the unit of a revision comes from. */
export type UnitOrigin = 'file' | 'assumed' | 'owner' | 'unknown';

export interface CompareSide {
  modelId: string;
  modelName: string;
  revisionId: string;
  /** "b": the name without the word Revision. */
  label: string;
  status: FitStatus;
  isInUse: boolean;
  /** `null` when the revision has no file yet. */
  view: ModelViewSource | null;
  /** Millimetres per unit of the file; `null` when the unit is unknown. */
  factor: number | null;
  unitOrigin: UnitOrigin;
  /** The unit the owner chose. */
  unit: 'mm' | 'cm' | 'inch' | null;
}

export type CompareAmount =
  | { kind: 'unknown' }
  | { kind: 'text'; text: string }
  | { kind: 'length'; mm: number }
  | { kind: 'footprint'; widthMm: number; depthMm: number }
  /** An exact decimal, as the API writes it. `isExact` shows two decimals, as for an estimate. */
  | { kind: 'grams'; grams: string; isExact: boolean }
  | { kind: 'seconds'; seconds: number }
  | { kind: 'result'; result: PrintResult }
  | { kind: 'no_good_print' }
  | { kind: 'no_estimate' };

/** From the left side to the right side. `null` where a difference would say nothing. */
export type CompareDifference =
  | { code: 'same' | 'different' | 'cannot_compare' }
  /** Positive is higher. */
  | { code: 'height'; mm: number }
  | { code: 'footprint'; widthMm: number; depthMm: number }
  /** Positive is more. */
  | { code: 'grams'; grams: string; isExact: boolean }
  /** Positive is longer. */
  | { code: 'seconds'; seconds: number };

export type CompareRowKey =
  'height' | 'footprint' | 'note' | 'material' | 'used' | 'estimate' | 'print_time' | 'result';

export interface CompareRow {
  key: CompareRowKey;
  /** `null` when this side has nothing, such as no note. */
  left: CompareAmount | null;
  right: CompareAmount | null;
  difference: CompareDifference | null;
}

export interface Comparison {
  left: CompareSide;
  right: CompareSide;
  /** `same_shape`: only the slicer settings differ. */
  sameness: 'same_file' | 'same_shape' | null;
  rows: readonly CompareRow[];
}

/** One line in the list of a side. The list holds the revisions of the model on that side. */
export interface RevisionChoice {
  revisionId: string;
  label: string;
  note: string | null;
  isNewest: boolean;
}

/** As in the address. `a` and `b` show one side on a phone; a wide window then shows both. */
export type CompareShown = 'side' | 'overlay' | 'a' | 'b';

/** What the page around it can do. Without it there is no button. */
export type CompareAction = 'print' | 'use' | 'set_unit' | 'add_revision';

/** What the owner asked for, with the revision it is about. */
export interface CompareRequest {
  action: CompareAction;
  revisionId: string | null;
  /** `use` only: it didn't fit or its print failed, so board M20 asks first. */
  asksFirst: boolean;
}
