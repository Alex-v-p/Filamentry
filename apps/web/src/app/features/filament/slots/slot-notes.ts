/** What a slot change does to running and unconfirmed prints, in words (H8, H17.10). */
import { formatTime } from '../../../core/format/instant';
import type { ChangedPrint } from './slot-types';

export interface PrintNote {
  heading: string | null;

  text: string;
}

export function printNotes(prints: readonly ChangedPrint[], slot: string): PrintNote[] {
  return prints.map((print) => noteOf(print, slot)).filter((note) => note !== null);
}

/** `slot` is "slot 1" or "the spool holder". */
function noteOf(print: ChangedPrint, slot: string): PrintNote | null {
  const name = print.name ?? 'A print';
  const startedAt = formatTime(print.started_at);
  const before = print.before.map((spool) => spool.label);
  const after = print.after.map((spool) => spool.label);

  switch (print.change) {
    case 'moves': {
      const heading = print.is_running ? 'This changes the print running now' : null;
      const started = startedAt === null ? '' : `${name} started at ${startedAt}, after the swap. `;
      const count = `will count on ${joined(after)}, not on ${joined(before)}.`;

      return { heading, text: `${started}${started ? 'It' : name} ${count}` };
    }
    case 'joins':
      return joinsNote(print, name, slot);
    case 'asks': {
      const started = startedAt === null ? '' : `${name} started at ${startedAt}, after this. `;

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
