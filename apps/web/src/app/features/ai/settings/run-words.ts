import type { components } from '../../../core/api/generated/api';
import { groupThousands } from '../../../shared/ui/numbers/amounts';
import { BLOCK_WORDS, providerReason } from './settings-words';

type Schemas = components['schemas'];

export type RunRow = Schemas['RunRow'];

export const TASK: Record<RunRow['sort'], string> = {
  question: 'Written answer',
  tags: 'Suggest tags',
  description: 'Model summary',
  camera_checks: 'Camera checks',
  trial: 'Camera detection trial',
  meaning: 'Compare models for search by meaning',
};

const STATUS: Record<RunRow['status'], string> = {
  queued: 'Waiting',
  running: 'Running',
  succeeded: 'Done',
  failed: 'Failed',
  timed_out: 'Gave up waiting',
  cancelled: 'Cancelled',
};

const STOP_REASONS: Readonly<Record<string, string>> = {
  ai_off: 'Stopped, AI was turned off',
  feature_off: 'Stopped, this feature was turned off',
  sample_ai_off: 'Stopped, the sample AI was turned off',
  restarted: 'Filamentry restarted',
  ai_timed_out: 'Timed out',
  cancelled: 'Cancelled',
  not_started: 'Not started',
  no_sample_answer: 'The sample AI has no answer for this',
  sample_only: 'The sample AI only knows the sample data',
};

export function stopReason(code: string | null): string | null {
  return code ? (STOP_REASONS[code] ?? providerReason(code) ?? 'Reason unknown') : null;
}

export function runStatus(run: RunRow): string {
  return stopReason(run.stop_reason) ?? STATUS[run.status];
}

export function count(value: number): string {
  return groupThousands(String(value));
}

export function runProgress(run: RunRow): string | null {
  if (run.sort === 'camera_checks' && run.done !== null) {
    return `Checked ${count(run.done)} ${run.done === 1 ? 'picture' : 'pictures'}`;
  }

  if (run.done !== null && run.total !== null) {
    const things = run.sort === 'trial' ? 'pictures' : 'models';

    return `${count(run.done)} of ${count(run.total)} ${things} done`;
  }

  return null;
}

export function actionLabel(run: RunRow, inDetails: boolean): string {
  switch (run.button) {
    case 'cancel':
      return inDetails ? 'Cancel this run' : 'Cancel';
    case 'try_again':
      return 'Try again';
    case 'continue':
      return 'Continue';
    case 'details':
      return 'Details';
  }
}

export function actionBlock(run: RunRow, aiOff: boolean): string | null {
  if (aiOff && (run.button === 'try_again' || run.button === 'continue')) {
    return 'Needs AI';
  }

  return run.button_off ? BLOCK_WORDS[run.button_off] : null;
}

const THINGS: Readonly<Record<string, readonly [string, string]>> = {
  attempt: ['print', 'prints'],
  print: ['print', 'prints'],
  model: ['model', 'models'],
  revision: ['revision', 'revisions'],
  plate: ['plate', 'plates'],
  spool: ['spool', 'spools'],
  picture: ['picture', 'pictures'],
  collection: ['collection', 'collections'],
};

export function usedThings(things: Schemas['UsedThings'][]): string | null {
  const named = things.flatMap(({ kind, count: amount }) => {
    const names = THINGS[kind];

    return names ? [`${count(amount)} ${names[amount === 1 ? 0 : 1]}`] : [];
  });

  return named.length ? named.join(', ') : null;
}

export function outcomeWords(outcome: string | null): string | null {
  switch (outcome) {
    case 'not_decided':
      return 'Not decided yet';
    case 'accepted':
      return 'Accepted';
    case 'rejected':
    case 'turned_down':
      return 'Turned down';
    case 'ended':
      return 'Ended';
    case 'undone':
      return 'Undone';
    case null:
      return null;
    default:
      return 'Outcome unknown';
  }
}
