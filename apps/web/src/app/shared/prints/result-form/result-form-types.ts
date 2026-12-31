/**
 * The contract of the one form for the result of a print (D6, "Result form"). Callers pass ids and
 * the use, nothing else: everything on the form is asked of the server.
 */

import type { ResultAction, UndoRef } from '../../../core/api/quick-contracts';

export type { ResultAction, ResultFormFacts, UndoRef } from '../../../core/api/quick-contracts';

interface ResultOptions {
  repairReason?: string;
  warned?: { basis: string; spools: import('./api-types').SpoolEffect[] };
  displayed?: {
    channels?: (number | null)[];
    spools?: string[];
    grams?: string | null;
    pieces?: number | null;
    ids?: string[];
  };
  outsidePlan?: boolean;
  basis?: string;
  version?: number;
  focus?: 'grams' | 'pieces' | 'spool' | 'name';
}

export type ResultFormInput = ResultOptions & ResultSubject;

type ResultSubject =
  | { use: 'confirm'; printId: string }
  | { use: 'change'; printId: string; startAt?: 'first-open-line' }
  | {
      use: 'log';
      about?: {
        modelId?: string;
        revisionId?: string;
        plateId?: string;
        plannedRunId?: string;
        name?: string;
      };
    };

export type ResultFormOutcome = ResultOutcome & { notice?: string; undo?: UndoRef | null };

type ResultOutcome =
  | { kind: 'saved'; printId: string; stillOpen: boolean; undoEventId: string }
  // "Not counted yet, maybe the same as another print".
  | { kind: 'not-counted'; printId: string }
  | { kind: 'merged'; printId: string; runs: 'yes' | 'no' | 'not-known' }
  | { kind: 'later' }
  | { kind: 'cancelled' };

/** Where the form stands: a side column, a drawer (a page on a phone) or a page. */
export type ResultFormHost = 'panel' | 'drawer' | 'page';

/** Only the existing sheet receives an initial choice when a quick action needs repair. */
export type ResultSheetInput = ResultFormInput & { initialAction?: ResultAction };
