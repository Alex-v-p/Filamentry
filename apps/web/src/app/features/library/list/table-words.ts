/** The words of the columns "Revision that fits", "Last print" and "Filament" (board G41). */
import type { components } from '../../../core/api/generated/api';
import { fitChoice } from '../data/offline-search';
import type { ModelSummary } from '../data/library-types';
import { StatusLine, revisionName } from '../tiles/status-line';

type Schemas = components['schemas'];

/** The same three answers as the filter "Fit", with the revision named where there is one. */
export function revisionThatFits(model: ModelSummary): StatusLine {
  switch (fitChoice(model)) {
    case 'fits':
      return { kind: 'ok', icon: 'check', words: fittingName(model) };
    case 'poor_or_failed':
      return { kind: 'warn', icon: 'warn', words: 'None yet' };
    default:
      return { kind: 'none', icon: 'q', words: 'Not checked' };
  }
}

/** One part has one revision to name; several have one each. */
function fittingName({ standing }: ModelSummary): string {
  if (standing.needed_parts > 1) {
    return 'All parts fit';
  }

  // The owner can use another revision than the one that fits, and the API doesn't name the latter.
  const [part] = standing.in_use;
  const label = part?.fit === 'fit_confirmed' ? part.revision_label : null;

  return label ? revisionName(label) : 'Fits';
}

const RESULT_WORDS: Record<Schemas['PrintResult'], string> = {
  good: 'printed',
  partly_good: 'partly good',
  failed: 'failed',
  cancelled: 'cancelled',
  unknown: 'to confirm',
};

const OUTCOME_RESULTS: Record<Schemas['PrintOutcome'], Schemas['PrintResult']> = {
  success: 'good',
  failed: 'failed',
  cancelled: 'cancelled',
  unknown: 'unknown',
};

/** The result the owner gave, which alone knows "partly good"; else how the print ended. */
export function lastResultWords(
  result: Schemas['PrintResult'] | null | undefined,
  outcome: Schemas['PrintOutcome'],
): string {
  return RESULT_WORDS[result ?? OUTCOME_RESULTS[outcome]];
}

/** Null without grams. A plate without grams is not a source. */
export function gramsSource(grams: Schemas['NeededGrams']): string | null {
  if (grams.known_g === null || grams.known_g === undefined) {
    return null;
  }

  // ASSUMPTION(list-plate-count): the board also says how many plates were counted; the API
  // only counts all plates, the optional ones too, so the number is left out.
  const words = { slicer: 'Slicer', entered: 'Entered', last_print: 'Used last time' };
  const source = grams.source ? words[grams.source] : null;
  const waste = grams.waste_missing ? 'without colour-change waste' : null;

  return [source, waste].filter(Boolean).join(', ') || null;
}
