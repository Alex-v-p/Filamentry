import type { components } from '../../../core/api/generated/api';
import { formatDuration } from '../../../core/format/duration';

export type PlanSummary = components['schemas']['PlanSummaryView'];

type MoveView = components['schemas']['MoveView'];

type State = PlanSummary['state'];

const STATES: Record<State, { words: string; kind: 'ok' | 'none' }> = {
  proposal: { words: 'Proposed', kind: 'none' },
  accepted: { words: 'In use', kind: 'ok' },
  turned_down: { words: 'Turned down', kind: 'none' },
  replaced: { words: 'Replaced', kind: 'none' },
  undone: { words: 'Undone', kind: 'none' },
  finished: { words: 'Finished', kind: 'ok' },
  removed: { words: 'Removed', kind: 'none' },
};

export function stateWords(state: State): { words: string; kind: 'ok' | 'none' } {
  return STATES[state];
}

/**
 * Every start differs between two clocks, which says nothing: then only another place or spool
 * counts as a move.
 */
export function movesShown(moves: readonly MoveView[], hasTwoClocks: boolean): readonly MoveView[] {
  const spools = (used: MoveView['spools_now']) => used.map((spool) => spool.spool_id).join();

  return hasTwoClocks
    ? moves.filter(
        (move) =>
          move.place_before !== move.place_now ||
          spools(move.spools_before) !== spools(move.spools_now),
      )
    : moves;
}

/** A turned down plan has no number: its cause is its name. */
export function versionName(summary: PlanSummary): string {
  return summary.number === null ? summary.title : `Version ${summary.number}`;
}

/** "1 h 1 min later", "Same"; "Unknown" when one of the two isn't known. */
export function differenceWords(before: string | null, now: string | null): string {
  if (before === null || now === null) {
    return 'Unknown';
  }

  const seconds = (Date.parse(now) - Date.parse(before)) / 1000;

  if (seconds === 0) {
    return 'Same';
  }

  return `${formatDuration(Math.abs(seconds))} ${seconds > 0 ? 'later' : 'earlier'}`;
}
