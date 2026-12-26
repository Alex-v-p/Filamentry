/** "Slots it was in", newest first, with the time between them on the shelf (H1, H3). */
import { localDay } from '../../../core/format/instant';
import { formatDayPeriod } from '../../../shared/ui/numbers/times';
import { lineMoment } from '../forms/dates';
import type { SpoolPageData } from '../forms/plan-words';

export interface Stay {
  place: string;

  when: string;
}

type SlotStay = SpoolPageData['slots'][number];

export function slotStays(stays: readonly SlotStay[], nowMs: number): Stay[] {
  return stays.flatMap((stay, index) => {
    const rows = [{ place: placeName(stay), when: stayText(stay, nowMs) }];
    const earlier = stays[index + 1];
    const left = earlier?.loaded_until;

    // A whole day or more between two slots.
    if (left && localDay(left) !== localDay(stay.loaded_from)) {
      rows.push({
        place: 'On the shelf',
        when: formatDayPeriod(left, stay.loaded_from, nowMs) ?? '',
      });
    }

    return rows;
  });
}

function placeName(stay: SlotStay): string {
  return stay.slot_kind === 'feeder' ? `Slot ${stay.channel}` : 'Spool holder';
}

function stayText(stay: SlotStay, nowMs: number): string {
  if (stay.loaded_until === null) {
    return stay.since_unknown ? 'Since unknown' : `Since ${lineMoment(stay.loaded_from, nowMs)}`;
  }

  return formatDayPeriod(stay.loaded_from, stay.loaded_until, nowMs) ?? 'Unknown';
}
