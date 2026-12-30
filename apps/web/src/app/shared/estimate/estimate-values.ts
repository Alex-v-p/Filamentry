/**
 * What "Enter estimates" holds while it is typed, and what it hands back (D3, B7 and B31).
 * An empty field is unknown. "Not used" is something else: the colour is left out of these figures.
 */
import type { components } from '../../core/api/generated/api';
import { toThousandths } from '../../core/format/decimal';
import { parseDuration, durationText } from '../ui/forms/values/duration-text';
import { gramsText, parseGrams } from '../ui/forms/values/grams-text';

type Channel = components['schemas']['ChannelIn'];
type TypedEstimate = components['schemas']['TypedEstimateIn'];

export const MAX_LINES = 16;

const MAX_GRAMS = toThousandths('9999.99')!;

export interface EstimateColour {
  channel: number;
  material?: string | null;
  colour_name?: string | null;
  colour_hex?: string | null;
}

export interface EstimatePlate {
  /** `PlateOutcomeOut.key`; it comes back as the plate of the estimate. */
  key: string;
  title: string;
  /** The colours of the project or the sliced file; none known gives one unknown line. */
  colours: readonly EstimateColour[];
}

export interface EstimateLine {
  colour: EstimateColour;
  grams: string;
  isUsed: boolean;
  /** Added by the owner here, so it disappears instead of being "Not used". */
  isAdded: boolean;
}

export interface PlateTyping {
  key: string;
  lines: EstimateLine[];
  hours: string;
  minutes: string;
}

export function colourWords(colour: EstimateColour): string {
  const words = [colour.colour_name ?? colour.colour_hex, colour.material].filter(Boolean);

  return words.join(' ') || 'Unknown colour';
}

export function startTyping(plate: EstimatePlate, typed: TypedEstimate | undefined): PlateTyping {
  const known: EstimateColour[] = plate.colours.length > 0 ? [...plate.colours] : [{ channel: 1 }];
  const typedChannels: Channel[] = typed?.channels ?? [];
  const added = typedChannels.filter((one) => !known.some((c) => c.channel === one.channel));
  const lines = [...known, ...added].map((colour) => {
    const before = typedChannels.find((one) => one.channel === colour.channel);

    return {
      colour: { ...colour, ...before },
      // Avoid grouping in an editable field where a comma can mean a decimal.
      grams: gramsText(before?.grams ?? null).replaceAll(',', ''),
      isUsed: !(typed?.not_used ?? []).includes(colour.channel),
      isAdded: added.some((one) => one.channel === colour.channel),
    };
  });
  const time = durationText(typed?.duration_s ?? null);

  return { key: plate.key, lines, hours: time.hours, minutes: time.minutes };
}

/** Figures can have milligrams. A decimal point followed by three digits is not grouping. */
export function parseEstimateGrams(text: string): ReturnType<typeof parseGrams> {
  const number = text.trim().replace(/\s*(?:g|gram|grams)\.?$/i, '');
  const match = /^(\d+)[.,](\d{3})$/.exec(number);
  if (match) {
    return { value: `${match[1]}.${match[2]}`, problem: null };
  }

  return parseGrams(text);
}

/** Why this line can't be saved; empty when it can. */
export function gramsMistake(line: EstimateLine): string {
  if (!line.isUsed || line.grams.trim() === '') {
    return '';
  }

  const parsed = parseEstimateGrams(line.grams);

  if (parsed.problem !== null || parsed.value === null) {
    return 'Use a number, like 12.5.';
  }

  const amount = toThousandths(parsed.value)!;

  if (amount > MAX_GRAMS) {
    return 'That is more than 9,999.99 g. Check the figure.';
  }

  if (amount === 0n) {
    const name = colourWords(line.colour).toLowerCase();

    return `More than 0. Choose “Not used” if this plate doesn’t have ${name}. Leave it empty if you don’t know.`;
  }

  return '';
}

export function timeMistake(plate: PlateTyping): string {
  return parseDuration({ hours: plate.hours, minutes: plate.minutes }).problem ?? '';
}

/** "Not used" alone says no figure, and the server refuses such an estimate. */
export function plateMistake(plate: PlateTyping): string {
  const isLeftOut = plate.lines.some((line) => !line.isUsed);

  return isLeftOut && typedEstimate(plate, null) === null
    ? 'Enter the grams of a colour or the print time. “Not used” alone can’t be saved.'
    : '';
}

/** "90" minutes becomes 1 h 30 min; a mistake stays as typed. */
export function tidyTime(plate: PlateTyping): PlateTyping {
  const parsed = parseDuration({ hours: plate.hours, minutes: plate.minutes });

  return parsed.problem === null ? { ...plate, ...durationText(parsed.value) } : plate;
}

/** The line under a plate: a total only when every used colour has its grams. */
export function totalWords(plate: PlateTyping): string {
  const used = plate.lines.filter((line) => line.isUsed);
  const amounts = used.map((line) => {
    const parsed = parseEstimateGrams(line.grams);

    return gramsMistake(line) || parsed.value === null ? null : toThousandths(parsed.value);
  });

  if (amounts.some((amount) => amount === null)) {
    return 'The plate total stays unknown.';
  }

  const total = amounts.reduce((sum: bigint, amount) => sum + amount!, 0n);
  const whole = total / 1000n;
  const fraction = String(total % 1000n)
    .padStart(3, '0')
    .replace(/0+$/, '');

  return `Plate total ${whole}${fraction ? `.${fraction}` : ''} g`;
}

/** Null for a plate about which nothing was said. */
export function typedEstimate(plate: PlateTyping, includesWaste: boolean | null) {
  const duration = parseDuration({ hours: plate.hours, minutes: plate.minutes }).value;
  const channels = plate.lines.map((line) => ({
    channel: line.colour.channel,
    material: line.colour.material ?? null,
    colour_name: line.colour.colour_name ?? null,
    colour_hex: line.colour.colour_hex ?? null,
    grams: line.isUsed ? parseEstimateGrams(line.grams).value : null,
  }));
  const notUsed = plate.lines.filter((line) => !line.isUsed).map((line) => line.colour.channel);
  const saysSomething = duration !== null || channels.some((one) => one.grams !== null);

  if (!saysSomething) {
    return null;
  }

  return {
    plate: plate.key,
    channels,
    not_used: notUsed,
    duration_s: duration,
    grams_include_waste: includesWaste,
  } satisfies TypedEstimate;
}
