/** The only place of this drawer that turns the server's codes into sentences. */
import { formatGramsAmount, formatPrintTime, formatWhen } from '../../../shared/ui/numbers';
import type {
  CheckedLine,
  Need,
  PlanTimes,
  PrintAgain,
  PrintPlate,
  SinceFact,
  SliceNote,
  SmallestChange,
  SpoolOption,
  SpoolRef,
} from './print-types';

export type Tone = 'ok' | 'warn' | 'bad';

export interface VerdictWords {
  word: string;

  tone: Tone;

  /** What to do or to know, under the line. */
  notes: string[];
}

export function spoolName(spool: SpoolRef): string {
  return spool.code ? `${spool.label} (${spool.code})` : spool.label;
}

export function grams(value: string | null | undefined): string {
  return formatGramsAmount(value, 'exact') ?? 'Unknown';
}

const FITS: Partial<Record<CheckedLine['verdict'], VerdictWords>> = {
  enough: { word: 'Enough', tone: 'ok', notes: [] },
  tight: { word: 'Tight', tone: 'warn', notes: [] },
  probably_enough: { word: 'Probably enough', tone: 'warn', notes: [] },
};

const CANT: Record<string, VerdictWords> = {
  too_little: { word: 'Doesn’t fit', tone: 'bad', notes: [] },
  never_weighed: { word: 'Can’t tell', tone: 'warn', notes: ['This spool was never weighed.'] },
  in_use: { word: 'Can’t tell', tone: 'warn', notes: [] },
  no_spool_chosen: { word: 'Choose a spool', tone: 'warn', notes: [] },
  no_such_spool: { word: 'No spool', tone: 'bad', notes: ['There is no spool of this filament.'] },
  spool_gone: { word: 'Spool gone', tone: 'bad', notes: ['This spool isn’t there any more.'] },
  grams_unknown: { word: 'Grams unknown', tone: 'warn', notes: [] },
  check_ran_out: {
    word: 'Can’t tell',
    tone: 'warn',
    notes: ['Couldn’t work out whether the filament is enough.'],
  },
};

export function fits(line: CheckedLine): boolean {
  return line.verdict in FITS;
}

export function verdictWords(line: CheckedLine): VerdictWords {
  const spool = line.spools.at(-1);
  const name = spool?.spool.label ?? 'this spool';
  const base = FITS[line.verdict] ?? CANT[line.verdict];
  const notes = [...base.notes];
  let word = base.word;

  if (line.waste_missing && (line.verdict === 'enough' || line.verdict === 'tight')) {
    word = `${word} without colour-change waste`;
  }

  if (spool?.is_old_reading && FITS[line.verdict]) {
    notes.push('Old reading: it was weighed more than 30 days ago.');
  }

  for (const doubt of line.doubts) {
    if (doubt === 'print_leaves_out_waste') {
      const print = spool?.used_by?.name ?? 'A print';
      const state = spool?.used_by?.end === 'ended' ? 'isn’t confirmed yet' : 'is still printing';

      notes.push(
        `${print} ${state}, and its estimate leaves out colour-change waste. Weigh ${name} after the print.`,
      );
    } else if (doubt === 'last_print_left_out_waste') {
      notes.push(
        `The last print was taken off without colour-change waste. Weigh ${name} to be sure.`,
      );
    } else {
      notes.push('You entered this weight as a guess. Weigh it to be sure.');
    }
  }

  if (line.verdict === 'too_little' && line.short_g) {
    notes.push(`${name} is ${formatGramsAmount(line.short_g, 'short')} for one copy.`);
  }

  if (line.verdict === 'in_use') {
    const print = spool?.used_by?.name ?? 'A print';

    notes.push(
      spool?.used_by?.end === 'ended'
        ? `${print} isn’t confirmed yet. Confirm it, or weigh the spool.`
        : spool?.used_by?.end === 'not_known'
          ? `${print} may still be printing from it.`
          : `${print} is still printing from it. Weigh it after the print, or confirm the print.`,
    );
  }

  return { word, tone: base.tone, notes };
}

/** "Still needed", one sentence per code. `plate` is empty for a model with one plate. */
const NEEDS: Record<Need['code'], (need: Need, plate: string, name: string) => string> = {
  use_revision: () => 'Another revision is in use. Only that one can be planned.',
  approve_filament: (_need, plate) => `Your OK for another filament${plate}.`,
  slice_for_material: (_need, plate) => `A new sliced file for the other material${plate}.`,
  new_estimate: (_need, plate) => `A new estimate${plate}, or enter the figures.`,
  confirm_estimate: (_need, plate) => `Your OK for the estimate${plate}.`,
  figures_not_in_use: (_need, plate) =>
    `Other figures${plate || ' of this plate'} are in use. Press “Use these figures” to plan with these.`,
  choose_spool: (_need, plate) => `A spool for every colour${plate}.`,
  spool_gone: (need, _plate, name) =>
    `${need.spool ? name : 'The spool'} isn’t there any more. Choose another.`,
  spool_never_weighed: (_need, _plate, name) => `${name} was never weighed. Weigh it first.`,
  spool_in_use: (need, _plate, name) =>
    `A print is using ${name}, so nobody knows what is left.` +
    (need.better_spool ? ` ${need.better_spool.label} has enough.` : ''),
  spool_too_light: (need, _plate, name) =>
    `${name} has too little filament` +
    (need.short_g ? `, ${formatGramsAmount(need.short_g, 'short')}.` : '.'),
  no_such_spool: () => 'A spool of this filament.',
  check_ran_out: () => 'Couldn’t work out whether the filament is enough. Try again.',
  grams: (_need, plate) => `The grams of every colour${plate}.`,
  print_time: (_need, plate) => `Add a print time${plate} to continue.`,
};

export function needWords(need: Need, plates: readonly PrintPlate[]): string {
  const plate = plates.length > 1 ? plates.find((one) => one.plate_id === need.plate_id) : null;
  const name = need.spool?.label ?? 'This spool';

  return NEEDS[need.code](need, plate ? ` for ${plateTitle(plate)}` : '', name);
}

export function plateTitle(plate: PrintPlate): string {
  return plate.name ?? (plate.number ? `plate ${plate.number}` : 'the plate');
}

/** The title when the copies don't fit; null when they do. */
export function fitTitle(answer: PrintAgain): string | null {
  if (!answer.lines.some((line) => line.verdict === 'too_little')) {
    return null;
  }

  const fitting = answer.copies_fitting;

  if (answer.plates.length > 1) {
    const ticked = answer.plates.filter((plate) => plate.is_ticked);
    const fits = ticked.filter((plate) => answer.plates_fitting.includes(plate.plate_id!));

    if (fits.length > 0 && fits.length < ticked.length) {
      const names = fits.map((plate) => plateTitle(plate)).join(' and ');

      return `${names} fits, the others don’t`;
    }
  }

  if (fitting === 0 && answer.copies > 1) {
    return `${answer.copies} copies don’t fit`;
  }

  if (fitting !== null && fitting > 0 && fitting < answer.copies) {
    return `${fitting} of ${answer.copies} copies ${fitting === 1 ? 'fits' : 'fit'}`;
  }

  return 'This doesn’t fit';
}

export function changeWords(change: SmallestChange, plates: readonly PrintPlate[]): string {
  const later = change.may_fit ? ' It may fit once the print on the spool is over.' : '';

  switch (change.kind) {
    case 'fewer_copies':
      return change.copies === 1
        ? `Plan one copy.${later}`
        : `Plan ${change.copies} copies.${later}`;
    case 'fewer_plates': {
      const names = plates
        .filter((plate) => change.plate_ids?.includes(plate.plate_id!))
        .map(plateTitle)
        .join(' and ');

      return `Plan ${names} only.`;
    }
    case 'weigh_spool':
      return (
        `Weigh ${change.spool?.label ?? 'the spool'} again: it is only ` +
        `${formatGramsAmount(change.short_g, 'short') ?? 'a little short'}.`
      );
    case 'another_spool':
      return `Use ${change.spool ? spoolName(change.spool) : 'another spool'}.`;
  }
}

const GROUPS: Record<SpoolOption['group'], string> = {
  enough: 'Enough',
  can_be_chosen: 'Spools',
  in_use: 'In use by a print, not free yet',
  another_colour: 'Another colour',
  another_material: 'Another material',
  too_little: 'Too little',
  never_weighed: 'Never weighed',
};

export function optionWords(option: SpoolOption): {
  text: string;
  detail: string;
  group: string;
  unavailable?: string;
} {
  const filament = [option.material, option.colour_name].filter(Boolean).join(' ');
  const free = option.free_g ? `${formatGramsAmount(option.free_g, 'free')} free` : 'Not known';
  const unavailable =
    option.group === 'in_use'
      ? option.used_by?.end === 'ended'
        ? `Confirm ${option.used_by.name ?? 'the print'}, or weigh it`
        : `${option.used_by?.name ?? 'A print'} is still printing from it`
      : option.group === 'too_little'
        ? (formatGramsAmount(option.short_g, 'short') ?? 'Too little')
        : undefined;

  return {
    text: spoolName(option.spool),
    detail: `${filament}, ${free}`,
    group: GROUPS[option.group],
    ...(unavailable ? { unavailable } : {}),
  };
}

export function sliceReason(note: SliceNote): string {
  const file = note.because_of?.name ?? 'the file';

  switch (note.reason) {
    case 'figures_from_gcode':
      return `Your figures come from ${file}. Filamentry keeps that one for the figures only.`;
    case 'figures_entered':
      return 'You entered the figures, so there is no sliced file to print yet.';
    case 'figures_from_last_print':
      return 'The figures come from your last print, and there is no sliced file for them.';
    case 'sliced_before_change':
      return `${file} was sliced before the change, so it isn’t the file to print any more.`;
    case 'only_estimates':
      return `${file} only has estimates in it, not the sliced plate.`;
    case 'other_filament':
      return `${file} is sliced for another filament.`;
    case 'never_sliced':
      return 'This model was never sliced.';
  }
}

const ROWS: Record<SinceFact['row'], string> = {
  revision: 'Revision',
  file: 'File',
  nozzle: 'Nozzle',
  settings: 'Settings',
  material: 'Material',
  spool: 'Spool',
  slot: 'Slot',
};

export function sinceWords(fact: SinceFact): { name: string; sentence: string } {
  const name = ROWS[fact.row];
  const subject = name.toLowerCase();
  const value = fact.now;

  switch (fact.state) {
    case 'same':
      return { name, sentence: value ? `Still ${value}.` : `The ${subject} is the same.` };
    case 'changed':
      return {
        name,
        sentence:
          value && fact.before
            ? `Changed from ${fact.before} to ${value}.`
            : `The ${subject} changed.`,
      };
    case 'new':
      return { name, sentence: value ? `New ${subject}: ${value}.` : `The ${subject} is new.` };
    case 'unknown':
      return {
        name,
        sentence: value
          ? `Now ${value}. The previous ${subject} is unknown.`
          : `The current ${subject} is unknown.`,
      };
  }
}

export function spoolText(line: CheckedLine, copies: number): string {
  const amounts = line.spools.map((one) => {
    const name = spoolName(one.spool);
    const free = formatGramsAmount(one.free_g, 'free');
    const said = free?.endsWith(' short')
      ? `${name} is ${free}.`
      : free
        ? `${name} has ${free} free.`
        : `The amount free on ${name} is unknown.`;

    if (one.copies < 1 || copies < 2) {
      return said;
    }

    return `${said} Chosen for ${one.copies} ${one.copies === 1 ? 'copy' : 'copies'}.`;
  });

  const need = formatGramsAmount(line.need_g, 'used');

  if (need !== null) {
    amounts.push(`${copies > 1 ? 'Each copy needs' : 'This needs'} ${need}, spare included.`);
  }

  return amounts.join(' ');
}

export function incompleteWords(plate: PrintPlate): string {
  const missingGrams = !plate.lines.length || plate.lines.some((line) => line.grams === null);

  if (missingGrams && plate.duration_s === null) {
    return 'Grams and print time are missing.';
  }

  if (missingGrams) {
    return 'Filament grams are missing.';
  }

  return plate.duration_s === null
    ? 'Print time is missing.'
    : 'Check the estimate for this plate.';
}

export interface TimeRow {
  label: string;

  text: string;
}

/** `ticked`: the plates the times were worked out for; `print.plate` is a place in that list. */
export function timeRows(
  times: PlanTimes,
  ticked: readonly PrintPlate[],
  nowMs: number,
): TimeRow[] {
  const when = (value: string) =>
    formatWhen(value, nowMs, { withTime: true, style: 'moment' })?.text ?? 'Unknown';

  return times.prints.map((print) => ({
    label: `Copy ${print.copy}` + (ticked.length > 1 ? `, ${plateTitle(ticked[print.plate])}` : ''),
    text:
      `Start ${when(print.start_at)}, ` +
      (print.take_off_at ? `take off ${when(print.take_off_at)}` : `ends ${when(print.ends_at)}`),
  }));
}

export const LIMIT_WORDS: Record<NonNullable<PlanTimes['limited']>, string> = {
  none_within_7_days:
    'No moment within 7 days after your plan fits your hours. You can still add it.',
  no_hours: 'Your hours aren’t set, so no start can be given.',
  end_unknown: 'It isn’t known when the printer is free, so no start can be given.',
};

export function duration(seconds: number | null): string {
  return formatPrintTime(seconds) ?? 'Unknown';
}

export const FIGURES_FROM: Record<'slicer' | 'entered' | 'last_print', string> = {
  slicer: 'From the slicer',
  entered: 'Entered by you',
  last_print: 'From your last print, not a slicer figure',
};
