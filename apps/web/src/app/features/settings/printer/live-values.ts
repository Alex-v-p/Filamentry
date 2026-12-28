/*
 * The rows of "What your printer gives right now" (docs/design/D9.md, F20 and F36). Unknown stays
 * unknown: every state has its own words (F21.15).
 */
import type { components } from '../../../core/api/generated/api';
import { formatAge } from '../../../core/format/age';
import { formatTime, parseInstant } from '../../../core/format/instant';
import type { StatusKind } from '../../../shared/ui/feedback';
import type { IconName } from '../../../shared/ui/icon/icons';

export type PrinterView = components['schemas']['PrinterView'];

type SignalState = components['schemas']['SignalState'];

export type Slot = components['schemas']['FilamentSlots']['slots'][number];

export interface LiveValue {
  kind: StatusKind;
  icon: IconName;
  words: string;
}

/** The printer has four slots when it doesn't say how many. */
const USUAL_SLOTS = 4;

/**
 * `nowMs` is the time on the printer's clock; the recording has one of its own.
 * `observedAt` is when the value was last read.
 */
export function signalValue(
  state: SignalState,
  observedAt: string | null | undefined,
  nowMs: number,
  freshIcon: IconName,
): LiveValue {
  const age = formatAge(observedAt, nowMs);

  if (state === 'fresh' && age !== null) {
    return { kind: 'ok', icon: freshIcon, words: `From ${age}` };
  }

  if ((state === 'fresh' || state === 'stale') && parseInstant(observedAt) !== null) {
    return { kind: 'warn', icon: 'clock', words: `Old, last seen ${formatTime(observedAt)}` };
  }

  switch (state) {
    case 'unavailable':
      return { kind: 'none', icon: 'camoff', words: 'Unavailable now' };
    case 'unsupported':
      return { kind: 'none', icon: 'minus', words: 'Not supported' };
    case 'permission_denied':
      return { kind: 'none', icon: 'lock', words: 'No permission' };
    default:
      return { kind: 'none', icon: 'q', words: 'Unknown, never received' };
  }
}

/** "2 set, 1 empty, 1 unknown". A slot that isn't listed is unknown. */
export function slotsValue(slots: readonly Slot[], channels: number | null): LiveValue {
  const feeder = slots.filter((slot) => slot.slot_kind === 'feeder');
  const set = feeder.filter((slot) => slot.content === 'spool').length;
  const empty = feeder.filter((slot) => slot.content === 'empty').length;
  const unknown = Math.max(feeder.length, channels ?? USUAL_SLOTS) - set - empty;
  const words = [
    set > 0 ? `${set} set` : '',
    empty > 0 ? `${empty} empty` : '',
    unknown > 0 ? `${unknown} unknown` : '',
  ]
    .filter(Boolean)
    .join(', ');

  return { kind: 'none', icon: set + empty > 0 ? 'info' : 'q', words };
}
