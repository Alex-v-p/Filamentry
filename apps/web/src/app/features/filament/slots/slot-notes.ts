/** What a slot change does to prints, in words (H8, H17.10). */
import { sumGrams } from '../../../core/format/grams';
import { formatTime } from '../../../core/format/instant';
import type { ChangedPrint, ConfirmedPrint } from './slot-types';
import { usedGrams } from './slot-words';

export interface PrintNote {
  heading: string | null;

  text: string;
}

/** For running and unconfirmed prints. `since` is the moment that the owner chose, if known. */
export function printNotes(
  prints: readonly ChangedPrint[],
  slot: string,
  since: string | null,
): PrintNote[] {
  return prints.map((print) => noteOf(print, slot, since)).filter((note) => note !== null);
}

/** For confirmed prints that the change contradicts, and that ask nothing after saving. */
export function stayingNotes(prints: readonly ConfirmedPrint[]): PrintNote[] {
  const spoolIds = [...new Set(prints.map((print) => print.from_spool.id))];

  return spoolIds.map((id) => ({
    heading: null,
    text: stayingText(prints.filter((print) => print.from_spool.id === id)),
  }));
}

function stayingText(prints: readonly ConfirmedPrint[]): string {
  const [first] = prints;
  const spool = first.from_spool.label;
  const count = new Set(prints.map((print) => print.attempt_id)).size;
  const otherwise = 'Another spool? Change it on the print.';

  if (count > 1) {
    return `${count} prints are confirmed on ${spool}, and that stays. ${otherwise}`;
  }

  const name = first.name ?? 'A print';
  // One print can have two filaments from the same spool.
  const used = sumGrams(prints.map((print) => print.grams));
  const estimated = prints.find(
    ({ provenance }) => provenance && provenance !== 'manual' && provenance !== 'measured',
  );
  const grams = used.unknownCount > 0 ? null : usedGrams(used.known, estimated?.provenance);

  return grams === null
    ? `How much ${name} used of ${spool} is unknown, and that stays. ${otherwise}`
    : `${name} is confirmed with ${grams} on ${spool}, and that stays. ${otherwise}`;
}

/** `slot` is "slot 1" or "the spool holder". */
function noteOf(print: ChangedPrint, slot: string, since: string | null): PrintNote | null {
  const name = print.name ?? 'A print';
  const startedAt = formatTime(print.started_at);
  const before = print.before.map((spool) => spool.label);
  const after = print.after.map((spool) => spool.label);

  // Only when what is in the slot now turns out to have gone in later.
  const isEarlier =
    print.started_at !== null && since !== null && Date.parse(print.started_at) < Date.parse(since);
  const order = isEarlier ? 'before' : 'after';

  switch (print.change) {
    case 'moves': {
      const heading = print.is_running ? 'This changes the print running now' : null;
      const started =
        startedAt === null ? '' : `${name} started at ${startedAt}, ${order} the swap. `;
      const notOn = before.length ? `, not on ${joined(before)}` : '';
      const count = `will count on ${joined(after)}${notOn}.`;

      return { heading, text: `${started}${started ? 'It' : name} ${count}` };
    }
    case 'joins':
      return joinsNote(print, name, slot);
    case 'asks': {
      const started = startedAt === null ? '' : `${name} started at ${startedAt}, ${order} this. `;

      return { heading: null, text: `${started}It will ask you which spool it used.` };
    }
    default:
      return null;
  }
}

function joinsNote(print: ChangedPrint, name: string, slot: string): PrintNote {
  const spools = print.after.map((spool) => spool.label);

  if (print.has_unknown_spool) {
    const old = joined(spools);

    return {
      heading: `${name} now uses ${old} and an unknown spool`,
      text:
        `New plates can’t use ${old}, or a spool that may be in ${slot}, until you confirm ` +
        'the print with the grams of each, or weigh them after the print.',
    };
  }

  return {
    heading: `${name} now uses ${joined(spools)}`,
    text:
      'It started before this swap, so both may have lost filament. New plates can’t use ' +
      `${joined(spools)} until you confirm the print with the grams of each, or weigh them ` +
      'after the print.',
  };
}

function joined(names: readonly string[]): string {
  return names.length < 2
    ? (names[0] ?? '')
    : `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`;
}
