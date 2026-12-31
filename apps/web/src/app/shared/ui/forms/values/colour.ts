import { lengthProblem } from './text-rules';

/** The colour of a filament; `null` in its place means Unknown. */
export interface FilamentColour {
  name: string;
  /** #RRGGBB in capitals. */
  hex: string;
}

export interface ColourText {
  name: string;
  code: string;
}

export interface ColourMistake {
  part: 'name' | 'code';
  message: string;
}

const MAX_NAME_LENGTH = 40;

/** Filament colours are data, not theme colours (P6.10). */
export const SWATCHES: readonly FilamentColour[] = [
  { name: 'Black', hex: '#2A2D2B' },
  { name: 'White', hex: '#F7F7F4' },
  { name: 'Grey', hex: '#8C918E' },
  { name: 'Red', hex: '#C2362C' },
  { name: 'Orange', hex: '#E0682A' },
  { name: 'Yellow', hex: '#E3B92F' },
  { name: 'Green', hex: '#3E7D4E' },
  { name: 'Sage', hex: '#93AD8C' },
  { name: 'Blue', hex: '#34699F' },
  { name: 'Purple', hex: '#6C4E91' },
  { name: 'Brown', hex: '#76523A' },
  { name: 'Natural', hex: '#E7DFC9' },
];

export function readCode(text: string): string | null {
  const match = /^#?([0-9a-f]{6})$/i.exec(text.trim());

  return match ? `#${match[1].toUpperCase()}` : null;
}

export function readColour(text: ColourText): {
  value: FilamentColour | null;
  mistakes: ColourMistake[];
} {
  const name = text.name.trim();
  const hex = readCode(text.code);

  if (name === '' && text.code.trim() === '') {
    return { value: null, mistakes: [] };
  }

  const mistakes: ColourMistake[] = [];
  const nameProblem =
    name === '' ? 'Give the colour a name.' : lengthProblem(name, MAX_NAME_LENGTH);

  if (nameProblem) {
    mistakes.push({ part: 'name', message: nameProblem });
  }

  if (hex === null) {
    mistakes.push({ part: 'code', message: 'Use 6 characters, 0 to 9 and A to F' });
  }

  return { value: hex === null || nameProblem ? null : { name, hex }, mistakes };
}
