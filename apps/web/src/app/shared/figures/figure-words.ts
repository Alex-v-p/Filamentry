/** The only place that turns states, differences and "couldn't check" into words (D3). */
import type { components } from '../../core/api/generated/api';
import type { StatusKind } from '../ui/feedback';
import type { IconName } from '../ui/icon/icons';

type Schemas = components['schemas'];

export type EstimateState = Schemas['EstimateState'];
export type Verdict = Schemas['EstimateVerdictOut'];
type Compared = Schemas['ComparedValueOut'];

export interface StateWords {
  word: string;
  kind: StatusKind;
  icon: IconName;
}

const STATES: Record<EstimateState, StateWords> = {
  current: { word: 'Estimated', kind: 'ok', icon: 'check' },
  incomplete: { word: 'Incomplete', kind: 'warn', icon: 'q' },
  old: { word: 'Old estimate', kind: 'warn', icon: 'history' },
  not_confirmed: { word: 'Not confirmed yet', kind: 'warn', icon: 'info' },
  couldnt_compare: { word: 'Couldn’t compare', kind: 'warn', icon: 'q' },
};

export function stateWords(state: EstimateState): StateWords {
  return STATES[state];
}

/** The rows of "What is compared", as a thing to name: "Neither file says its ironing". */
const THINGS: Record<string, string> = {
  shape: 'shape',
  scale: 'scale',
  direction: 'side it lies on',
  copies: 'number of copies',
  printer: 'printer',
  nozzle: 'nozzle',
  material: 'material',
  colour: 'colour',
  layer_height: 'layer height',
  walls: 'walls',
  top_bottom_layers: 'top and bottom layers',
  infill: 'infill',
  infill_pattern: 'infill pattern',
  supports: 'supports',
  painted_supports: 'painted supports',
  brim_raft: 'brim and raft',
  painted_colours: 'painted colours',
  speeds: 'speed profile',
  object_settings: 'settings of one object',
  line_width: 'line width',
  flow: 'flow',
  height_profile: 'variable layer height',
  volume_speed: 'highest volume speed',
  ironing: 'ironing',
  prime_tower: 'prime tower',
  print_order: 'print order',
};

/** Rows whose words don't need the values. */
const PLAIN: Record<string, string> = {
  shape: 'The shape changed',
  direction: 'Lies on another side',
  infill_pattern: 'Another infill pattern',
  painted_supports: 'Painted supports changed',
  painted_colours: 'Painted colours changed',
  speeds: 'Speed profile changed',
  object_settings: 'Settings of one object changed',
  height_profile: 'Variable layer height changed',
};

function thing(row: string): string {
  return THINGS[row] ?? 'a setting';
}

function capital(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function differenceWords(difference: Compared): string {
  const { row, now, made_for: madeFor } = difference;
  const plain = PLAIN[row];

  if (plain) {
    return plain;
  }

  if (now === null || madeFor === null) {
    return `${capital(thing(row))} changed`;
  }

  return `${capital(thing(row))} ${now}, was ${madeFor}`;
}

/** The first two differences, then "and 3 more". */
function firstFew(words: readonly string[], shown: number): string {
  const rest = words.length - shown;

  return words.slice(0, shown).join(', ') + (rest > 0 ? ` and ${rest} more` : '');
}

const REASONS: Record<string, string> = {
  from_the_revision_before: 'From the revision before. The shape changed.',
  another_shape_was_sliced: 'Another shape was sliced.',
  project_question_is_open: 'Which project is yours is still open.',
  neither_file_has_settings: 'Neither file has print settings.',
  shape_not_read: 'The shape wasn’t read.',
  date_not_known: 'Neither file says when it was saved.',
};

/** Why the figures are as they are; empty when there is nothing to say. */
export function verdictLines(verdict: Verdict): string[] {
  const lines: string[] = [];

  if (verdict.differences.length > 0) {
    const words = verdict.differences.map(differenceWords);
    const advice = verdict.state === 'old' ? '. Slice it again.' : '.';

    lines.push(firstFew(words, 2) + advice);
  }

  const reason = verdict.reason ? REASONS[verdict.reason] : undefined;

  if (reason) {
    lines.push(reason);
  }

  if (verdict.not_checked.length > 0) {
    lines.push(`Couldn’t check: ${firstFew(verdict.not_checked.map(thing), 3)}.`);
  }

  if (verdict.not_compared.length > 0) {
    const things = verdict.not_compared.map(thing).join(', ');

    lines.push(`Not compared, because the material is different: ${things}.`);
  }

  if (verdict.missing_in_both.length > 0) {
    lines.push(`Neither file says its ${firstFew(verdict.missing_in_both.map(thing), 2)}.`);
  }

  return lines;
}
