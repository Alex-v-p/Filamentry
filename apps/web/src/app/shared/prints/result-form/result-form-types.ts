/**
 * The contract of the one form for the result of a print (D6, "Result form"). Callers pass ids and
 * the use, nothing else: everything on the form is asked of the server.
 */

export type ResultFormInput =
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

export type ResultFormOutcome =
  | { kind: 'saved'; printId: string; stillOpen: boolean; undoEventId: string }
  // "Not counted yet, maybe the same as another print".
  | { kind: 'not-counted'; printId: string }
  | { kind: 'merged'; printId: string; runs: 'yes' | 'no' | 'not-known' }
  | { kind: 'later' }
  | { kind: 'cancelled' };

/** Where the form stands: a side column, a drawer (a page on a phone) or a page. */
export type ResultFormHost = 'panel' | 'drawer' | 'page';
