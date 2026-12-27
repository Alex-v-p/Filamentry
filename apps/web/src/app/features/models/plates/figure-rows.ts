/** What a set of figures says in words. Totals and states are the server's. */
import type { components } from '../../../core/api/generated/api';
import { formatDuration } from '../../../core/format/duration';
import { formatGrams } from '../../../core/format/grams';
import { colourWords } from '../../../shared/estimate/estimate-values';
import { stateWords, verdictLines } from '../../../shared/figures/figure-words';
import type { FileRow } from '../files/file-actions';

export type FigureSet = components['schemas']['FigureSetOut'];

export interface FigureRows {
  id: string;
  set: FigureSet;
  state: ReturnType<typeof stateWords>;
  /** "13.10 g"; null when the colours are listed and there is no total. */
  total: string | null;
  colours: string[];
  time: string;
  source: string;
  lines: string[];
}

export function sourceWords(set: FigureSet, files: readonly FileRow[]): string {
  const { origin, model_file_id: fileId } = set.summary;

  if (origin === 'typed') {
    return 'Entered by you';
  }

  if (origin === 'last_print') {
    return 'From your last print, not a slicer figure';
  }

  const name = files.find((file) => file.id === fileId)?.name;

  return name ? `From ${name}` : 'From a sliced file that isn’t here any more';
}

export function figureRows(set: FigureSet, files: readonly FileRow[]): FigureRows {
  const colours = set.channels
    .filter((channel) => !set.not_used.includes(channel.channel))
    .map((channel) => `${colourWords(channel)}: ${formatGrams(channel.grams) ?? 'Unknown'}`);
  const lines = verdictLines(set.verdict);

  if (set.colour_change_waste === 'probably_missing') {
    lines.push('Filament flushed between colours is probably not included.');
  }

  if (set.shape_not_checked) {
    lines.push('Shape not checked.');
  }

  const forFilaments = set.summary.for_filaments;

  if (forFilaments) {
    const names = forFilaments.map((one) =>
      `${one.colour_name ?? ''} ${one.material ?? ''}`.trim(),
    );

    lines.unshift(`For ${names.join(', ')}`);
  }

  // Two colours of a plain .gcode have no total anywhere.
  const hasTotal = set.summary.origin !== 'gcode' || colours.length < 2;

  return {
    id: set.summary.estimate_id,
    set,
    state: stateWords(set.summary.state),
    total: hasTotal ? (formatGrams(set.total_grams) ?? 'Grams unknown') : null,
    colours: colours.length > 1 ? colours : [],
    time: formatDuration(set.duration_s) ?? 'Time unknown',
    source: sourceWords(set, files),
    lines,
  };
}
