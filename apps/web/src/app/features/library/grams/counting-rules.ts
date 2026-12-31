/** "How grams are counted" (board G36), about the filament and the limit that are chosen. */
import type { LibraryFilters } from '../data/library-filters';
import { andList } from '../filters/filter-words';

export function countingRules({ material, colour, maxg }: LibraryFilters): string[] {
  const colours = andList(colour.map((one) => one.toLowerCase())).replace(/ and /, ' or ');
  const materials = andList(material).replace(/ and /, ' or ');
  // "Unknown" isn't a colour or material that a plate's grams can be of, so no rule names it.
  const hasUnknown = [...colour, ...material].includes('unknown');
  const chosen = hasUnknown ? '' : [colours, materials].filter(Boolean).join(' ');

  return [
    ...(chosen ? [`Only the ${chosen} of a plate counts, not its other colours.`] : []),
    `One copy of one plate at a time. A model is listed when at least one plate is under ${maxg} g.`,
    'The slicer estimate comes first, then your own number, then what the last print used.',
    'The limit leaves out the spare. The grams with spare, 8 % plus 3 g, decide whether a spool has enough.',
    'A spool that a print outside your plan is using isn’t free until you confirm that print, or weigh the spool after it.',
  ];
}
