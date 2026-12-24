/**
 * The rows under a clear match, in this order: "Why it matches", "Last print", "Avoid". A row
 * without content is left out (D1, "Search").
 */
import type { ModelSummary, TextRange } from '../data/library-types';
import { revisionName } from '../tiles/status-line';
import { Phrase, Reason, listWords, reasonPhrase } from './search-words';

/** One sentence per reason, with the matched words marked. */
export function whyItMatches(reasons: readonly Reason[]): Phrase | null {
  let text = '';
  const ranges: TextRange[] = [];

  for (const reason of reasons) {
    const sentence = reason.field === 'name' ? nameSentence(reason) : reasonPhrase(reason);

    if (text) {
      text += ' ';
    }

    ranges.push(
      ...sentence.ranges.map(({ start, end }) => ({
        start: start + text.length,
        end: end + text.length,
      })),
    );
    text += `${sentence.text}.`;
  }

  return text ? { text, ranges } : null;
}

/** `Its name has Split and wall`. */
function nameSentence(reason: Reason): Phrase {
  const words = reason.ranges.map(({ start, end }) => reason.text.slice(start, end));
  const text = `Its name has ${listWords(words)}`;
  let from = 0;
  const ranges = words.map((word) => {
    const start = text.indexOf(word, from || 'Its name has '.length);

    from = start + word.length;

    return { start, end: from };
  });

  return words.length > 0 ? { text, ranges } : { text: 'Matched on its name', ranges: [] };
}

/** `12 January, revision b in black PETG, 12.70 g`; null when never printed. */
export function lastPrintText(
  model: ModelSummary,
  formatDay: (instant: string) => string,
  formatGrams: (grams: string | null) => string | null,
): string | null {
  const print = model.last_print;

  if (!print?.finished_at) {
    return null;
  }

  const revision = model.standing.in_use.find((part) => part.revision_id === print.revision_id);
  const colour = print.colour_name?.toLowerCase();
  const filament = [colour, print.material].filter(Boolean).join(' ');
  let what = revision?.revision_label ? `revision ${revision.revision_label}` : '';

  if (filament) {
    what = what ? `${what} in ${filament}` : filament;
  }

  return [formatDay(print.finished_at), what, formatGrams(print.grams)].filter(Boolean).join(', ');
}

/**
 * `Revision a: Lip did not sit flat`. When the note doesn't say what was wrong, or there is none,
 * the line says it: `r1 failed`, `Lid, revision 2 fits poorly: Shorter collar`.
 */
export function avoidText(model: ModelSummary): string | null {
  // Models that were kept on the device before the server sent this have no list.
  const lines = (model.avoid ?? []).map((row) => {
    const revision = revisionName(row.revision_label);
    const name = row.part_name
      ? `${row.part_name}, ${revision.replace(/^Revision/, 'revision')}`
      : revision;
    // The sentence gets its full stop from the page.
    const words = row.note?.replace(/\.+$/, '');

    if (words && row.note_says_why) {
      return `${name}: ${words}`;
    }

    const fault = `${name} ${row.kind === 'failed' ? 'failed' : 'fits poorly'}`;

    return words ? `${fault}: ${words}` : fault;
  });

  return lines.length > 0 ? [...new Set(lines)].join('. ') : null;
}
