import { sumGrams } from '../../core/format/grams';
import { grams } from '../../shared/prints/result-form/words';
import type { Print } from './printer-situation';

export function receiptUsage(print: Print): string {
  const lines = print.usage_lines;

  if (lines.length === 0) {
    return print.history_grams === null
      ? 'Filament used unknown'
      : `${grams(print.history_grams)} recorded`;
  }

  const total = sumGrams(lines.map((line) => line.grams));

  if (total.known === null) {
    return 'Filament used unknown';
  }

  const estimated = lines.some(
    (line) =>
      line.grams !== null &&
      (line.provenance === 'slicer' ||
        line.provenance === 'historical' ||
        line.provenance === 'predicted'),
  );
  const amount = `${estimated ? '≈' : ''}${grams(total.known)}`;

  return total.unknownCount ? `${amount} recorded · total unknown` : `${amount} used`;
}
