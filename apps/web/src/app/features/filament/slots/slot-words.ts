/** What a slot is called, and the messages after a change (H17.8). */
import { formatDate, formatTime, localDay } from '../../../core/format/instant';
import { formatGramsAmount } from '../../../shared/ui/numbers/amounts';
import type { SlotAddress, SlotOut } from '../data/filament-types';
import type { SlotContent } from './slot-types';

export function slotName(slot: SlotAddress): string {
  return slot === 'holder' ? 'Spool holder' : `Slot ${slot}`;
}

export function addressOf(place: Pick<SlotOut, 'slot_kind' | 'channel'>): SlotAddress {
  return place.slot_kind === 'feeder' && place.channel !== null ? place.channel : 'holder';
}

export function usedGrams(grams: string | null, provenance?: string | null): string | null {
  const amount = formatGramsAmount(grams, 'used');
  const estimated = !!provenance && provenance !== 'manual' && provenance !== 'measured';

  return estimated && amount !== null ? `≈${amount}` : amount;
}

/** The title of the drawer: "Change slot 1", "Load slot 3", "Set the spool holder". */
export function slotTitle(place: SlotOut): string {
  const verb = { spool: 'Change', empty: 'Load', unknown: 'Set' }[place.content];
  const name = place.slot_kind === 'feeder' ? `slot ${place.channel}` : 'the spool holder';

  return `${verb} ${name}`;
}

/** "18:00" for today, else "12 Jan", with the year when it is another one. */
export function shortMoment(instant: string, nowMs: number): string {
  const now = new Date(nowMs).toISOString();

  if (localDay(instant) === localDay(now)) {
    return formatTime(instant)!;
  }

  const date = formatDate(instant)!;
  const year = ` ${localDay(now)!.slice(0, 4)}`;

  return date.endsWith(year) ? date.slice(0, -year.length) : date;
}

/** "18:00" for today, else "12 Jan, 19:10". */
export function momentWords(instant: string, nowMs: number): string {
  const short = shortMoment(instant, nowMs);
  const time = formatTime(instant)!;

  return short === time ? time : `${short}, ${time}`;
}

export interface SlotMessage {
  content: SlotContent;

  spoolName: string;

  /** Null when the owner doesn't know since when. */
  since: string | null;

  /** The slot the spool was moved out of. */
  left: SlotAddress | null;
}

export function savedSlotText(slot: SlotAddress, saved: SlotMessage, nowMs: number): string {
  const name = slotName(slot);

  if (saved.content === 'empty') {
    return `${name} is empty`;
  }

  if (saved.content === 'unknown') {
    return `${name} set to Unknown`;
  }

  const since = saved.since === null ? '' : ` since ${shortMoment(saved.since, nowMs)}`;
  const loaded = `${name}: ${saved.spoolName}${since}`;

  return saved.left === null ? loaded : `${loaded}. ${slotName(saved.left)} is empty`;
}
