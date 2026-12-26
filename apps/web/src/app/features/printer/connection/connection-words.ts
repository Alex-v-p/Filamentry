/** Codes of the connection in words, and the table of what the printer can tell (J10). */
import { formatDuration } from '../../../core/format/duration';
import { formatTime, parseInstant } from '../../../core/format/instant';
import { CAMERA_THRESHOLDS, TELEMETRY_THRESHOLDS } from '../../../core/live/reading';
import type { components } from '../../../core/api/generated/api';
import type { IconName } from '../../../shared/ui/icon/icons';
import type { StatusKind } from '../../../shared/ui/feedback/status';
import { ageText, agoText } from '../live/words';

type Schemas = components['schemas'];

export type Stream = Schemas['StreamDetails'];

export type Details = Schemas['ConnectionDetails'];

type Ability = Schemas['AbilityState'];

/** A problem without words yet is left out. */
const PROBLEM_WORDS: Partial<Record<Schemas['ConnectionProblem'], string>> = {
  no_answer: 'The printer didn’t answer in time',
  refused: 'The printer refused the connection',
  no_free_connection: 'The printer has no free connection',
  damaged_pictures: 'The pictures arrive damaged',
  same_picture: 'The same picture keeps coming',
};

export interface Row {
  name: string;

  value: string;
}

function lostToday(times: number): string {
  if (times === 0) {
    return 'None';
  }

  return times === 1 ? 'Once' : `${times} times`;
}

function moment(value: string | null, nowMs: number): string {
  const time = formatTime(value);

  return time === null ? 'Unknown' : `${time}, ${agoText(value, nowMs)}`;
}

function rhythm(stream: Stream): string {
  const usual = `Every ${stream.usual_every_s} s while you look`;

  return stream.unwatched_every_s ? `${usual}, else every ${stream.unwatched_every_s} s` : usual;
}

function nextTryText(stream: Stream, nowMs: number): string | null {
  const next = parseInstant(stream.next_try_at);

  if (next === null || next <= nowMs || stream.tries_since === 0) {
    return null;
  }

  const wait = formatDuration((next - nowMs) / 1000);
  const then = stream.problem === 'no_free_connection' ? 'then less often' : 'then every 30 s';

  return `In ${wait}, ${then}`;
}

export function streamRows(stream: Stream, isCamera: boolean, nowMs: number): Row[] {
  const rows: (Row | null)[] = [
    { name: 'Updates', value: rhythm(stream) },
    {
      name: isCamera ? 'Last picture' : 'Last received',
      value: moment(stream.last_received_at, nowMs),
    },
    {
      name: isCamera ? 'Last connection' : 'Last answer',
      value: moment(stream.last_answer_at, nowMs),
    },
    { name: 'Lost today', value: lostToday(stream.lost_today) },
    {
      name: 'Tries since then',
      value: stream.tries_since === 0 ? 'None needed' : String(stream.tries_since),
    },
  ];
  const next = nextTryText(stream, nowMs);
  const problem = stream.problem === null ? 'None' : PROBLEM_WORDS[stream.problem];

  if (next !== null) {
    rows.push({ name: 'Next try', value: next });
  }

  if (isCamera) {
    rows.push({ name: 'Unreadable pictures', value: String(stream.unreadable) });
  }

  if (problem !== undefined) {
    rows.push({ name: 'Problem', value: problem });
  }

  return rows.filter((row) => row !== null);
}

export interface StreamState {
  kind: StatusKind;

  icon: IconName;

  words: string;
}

export interface StreamSituation {
  isCamera: boolean;

  isPaused: boolean;

  /** False when the app itself couldn't load this again. */
  isCurrent: boolean;

  /** Without a print the camera is not asked for pictures while nobody looks. */
  isPrinting: boolean;

  nowMs: number;
}

/** From this age on a stream counts as silent, also when the server names no problem. */
function silentAfterS(stream: Stream, isCamera: boolean): number {
  // Nobody looks at the camera on this page, so its slower rhythm applies.
  return isCamera
    ? Math.max(CAMERA_THRESHOLDS.unavailableAfterS, 2 * (stream.unwatched_every_s ?? 0))
    : TELEMETRY_THRESHOLDS.staleAfterS;
}

export function streamState(stream: Stream, situation: StreamSituation): StreamState {
  const { isCamera, isPaused, isCurrent, isPrinting, nowMs } = situation;
  const received = parseInstant(stream.last_received_at);

  if (!isCurrent) {
    return { kind: 'none', icon: 'q', words: 'Unknown' };
  }

  if (isPaused) {
    return { kind: 'none', icon: 'camoff', words: 'Not watching' };
  }

  if (received === null) {
    return { kind: 'warn', icon: 'clock', words: 'No answer yet' };
  }

  const hasNoProblem = stream.problem === null && stream.tries_since === 0;
  const isOld = (nowMs - received) / 1000 > silentAfterS(stream, isCamera);

  if (hasNoProblem && !isOld) {
    return { kind: 'ok', icon: 'check', words: 'Working' };
  }

  if (hasNoProblem && isCamera && !isPrinting) {
    return {
      kind: 'none',
      icon: 'clock',
      words: `Last picture ${agoText(stream.last_received_at, nowMs)}`,
    };
  }

  return {
    kind: 'warn',
    icon: 'clock',
    words: `No answer for ${ageText(stream.last_received_at, nowMs)}`,
  };
}

export interface SupportRow {
  what: string;

  state: Ability;

  note: string;
}

export const ABILITY_WORDS: Record<Ability, { words: string; kind: StatusKind; icon: IconName }> = {
  supported: { words: 'Supported', kind: 'ok', icon: 'check' },
  unavailable_now: { words: 'Unavailable now', kind: 'warn', icon: 'clock' },
  not_tested: { words: 'Not tested', kind: 'none', icon: 'q' },
  not_supported: { words: 'Not supported', kind: 'none', icon: 'minus' },
  no_permission: { words: 'No permission', kind: 'none', icon: 'lock' },
};

const ABILITIES: [Schemas['Capability'], string][] = [
  ['telemetry', 'Status and progress'],
  ['temperatures', 'Temperatures'],
  ['camera', 'Camera pictures'],
  ['channels', 'Which slot is in use'],
  ['job_transitions', 'Paused and cancelled'],
  ['device_alerts', 'Error codes'],
];

function noteFor(details: Details, ability: string, state: Ability, isCurrent: boolean): string {
  if (state === 'unavailable_now') {
    const stream = ability === 'camera' ? details.camera : details.status;
    const time = formatTime(stream?.last_received_at);

    return time === null ? '' : `Last received ${time}`;
  }

  if (ability === 'device_alerts') {
    return 'Shown as sent, without a meaning';
  }

  if (state === 'not_tested') {
    return 'Never seen on this printer';
  }

  return state === 'supported' && isCurrent ? 'Working now' : '';
}

/** `isCurrent`: the app watches and could load this again, so that "now" is true. */
export function supportRows(details: Details, isCurrent: boolean): SupportRow[] {
  const reported = ABILITIES.flatMap(([ability, what]) => {
    const state = details.support[ability];

    return state ? [{ what, state, note: noteFor(details, ability, state, isCurrent) }] : [];
  });

  return [
    ...reported,
    { what: 'Filament weight', state: 'not_supported', note: 'You weigh or confirm it' },
    { what: 'Which spool is loaded', state: 'not_supported', note: 'You set it yourself' },
  ];
}
