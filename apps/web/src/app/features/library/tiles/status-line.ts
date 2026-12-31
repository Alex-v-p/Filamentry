/**
 * The one status line of a tile (D1, "Tile"). The first line that applies wins: the table of a
 * model with one part, or the list for a model with several.
 */
import { timeText } from '../../planner/text/tentative';
import type { IconName } from '../../../shared/ui/icon/icons';
import type { StatusKind } from '../../../shared/ui/feedback';
import type { FactsState } from '../data/library-facts';
import type { ModelFacts, ModelSummary } from '../data/library-types';
import { plannedMoment, shortDate } from './tile-dates';

export interface StatusLine {
  kind: StatusKind;

  icon: IconName;

  words: string;

  /** The pieces of a build under way, drawn as a bar above the words. */
  bar?: { ready: number; needed: number };
}

/** Null while the facts it depends on are still coming: a grey line, never "Not printed yet". */
export type StatusAnswer = StatusLine | null;

export interface StatusOptions {
  nowMs: number;

  /** The large first tile names the next plate of a plan. */
  large?: boolean;

  /** Grams stand on the tile, so an estimate that only covers part of them says so. */
  showsGrams?: boolean;
}

const line = (kind: StatusKind, icon: IconName, words: string): StatusLine => ({
  kind,
  icon,
  words,
});

const neutral = (icon: IconName, words: string) => line('none', icon, words);

const count = (number: number, one: string, many: string) =>
  `${number} ${number === 1 ? one : many}`;

/** A model with several needed parts, or only optional ones: it shows the whole, never a part. */
export function isWholeModel(model: ModelSummary): boolean {
  const { needed_parts, in_use } = model.standing;

  return needed_parts > 1 || (needed_parts === 0 && in_use.length > 0);
}

export function statusLine(
  model: ModelSummary,
  facts: FactsState,
  options: StatusOptions,
): StatusAnswer {
  const grams = facts.state === 'ready' ? facts.facts.filament.value?.grams : null;

  if (options.showsGrams && grams && grams.known_g !== null && !grams.is_complete) {
    return neutral('q', 'Estimate not complete');
  }

  // A file that can't be read goes first and needs nothing else.
  if (model.standing.unreadable_file) {
    return line('bad', 'warn', 'Add the file again');
  }

  if (facts.state === 'loading') {
    return null;
  }

  const known = facts.state === 'ready' ? facts.facts : null;
  const unknown = neutral('q', 'Status unknown');

  if (!known || known.files.state !== 'ready') {
    return unknown;
  }

  const offlineSince = known.files.value?.folder_offline_since;

  if (offlineSince) {
    return line('warn', 'warn', `Folder offline since ${shortDate(offlineSince, options.nowMs)}`);
  }

  if (model.standing.has_holes) {
    return line('warn', 'warn', 'The mesh has holes');
  }

  if (known.files.value?.is_being_added) {
    return neutral('clock', 'Being added');
  }

  if (known.prints.state !== 'ready') {
    return unknown;
  }

  const running = known.prints.value?.running;

  if (running) {
    const progress = running.progress_pct.value;

    return neutral(
      'printer',
      progress === null || progress === undefined
        ? 'Printing'
        : `Printing, ${Math.round(progress)} %`,
    );
  }

  if (known.plan.state !== 'ready') {
    return unknown;
  }

  // Only a model with several parts is built in pieces.
  if (isWholeModel(model) && known.pieces?.state !== 'ready') {
    return unknown;
  }

  const build = isWholeModel(model) ? known.pieces.value : null;
  const underWay = build && !build.is_finished ? buildLine(model, build) : null;

  const found = underWay ?? plannedLine(model, known, options) ?? (build && builtLine(build));

  if (found) {
    return found;
  }

  const toConfirm = known.prints.value?.to_confirm ?? 0;

  return isWholeModel(model) ? wholeModelLine(model, toConfirm) : onePartLine(model, toConfirm);
}

type Build = NonNullable<ModelFacts['pieces']['value']>;

/** Status 6 and 7: what needs the owner first, else the bar. Null before the first piece. */
function buildLine(model: ModelSummary, build: Build): StatusLine | null {
  const failed = model.standing.parts_failed;

  if (failed > 0) {
    return line('warn', 'warn', `${count(failed, 'part', 'parts')} failed`);
  }

  if (build.pieces_ready < 1) {
    return null;
  }

  const ready = `${build.pieces_ready} of ${build.pieces_needed} pieces ready`;
  const unknown = build.plates_unknown
    ? `, unknown for ${count(build.plates_unknown, 'plate', 'plates')}`
    : '';

  return {
    ...neutral('parts', ready + unknown),
    bar: { ready: build.pieces_ready, needed: build.pieces_needed },
  };
}

/** "Built once", "Built twice", "Built 3 times". */
function builtLine({ is_finished, times_built }: Build): StatusLine | null {
  if (!is_finished || times_built < 1) {
    return null;
  }

  const times = times_built === 1 ? 'once' : times_built === 2 ? 'twice' : `${times_built} times`;

  return neutral('check', `Built ${times}`);
}

function plannedLine(
  model: ModelSummary,
  facts: ModelFacts,
  { nowMs, large }: StatusOptions,
): StatusLine | null {
  const plan = facts.plan.value;

  if (!plan) {
    return null;
  }

  const moment = plan.next_start_at && plannedMoment(plan.next_start_at, nowMs);

  // A plan without clock times is still a plan.
  if (!moment) {
    return neutral('plan', 'Planned, time unknown');
  }

  const when = timeText(moment, plan.is_tentative, 'sentence');
  const plates = facts.filament.value?.on_hand.plates_total ?? 1;

  if (!large || plates <= 1) {
    return neutral('plan', `Planned ${when}`);
  }

  const which = plan.has_started ? 'next' : 'first';

  return neutral('plan', `Planned, ${which} plate ${when}`);
}

/** "Revision b fits", but "r1 failed": the word only before a name of one or two characters. */
export function revisionName(label: string): string {
  return label.length <= 2 && !/^r\d$/i.test(label) ? `Revision ${label}` : label;
}

/** The same name in the middle of a sentence: "revision b", "r2". */
function nextName(label: string): string {
  return revisionName(label).replace(/^Revision/, 'revision');
}

function onePartLine(model: ModelSummary, toConfirm: number): StatusLine {
  const { standing } = model;
  const part = standing.in_use.find((one) => one.kind === 'needed') ?? standing.in_use[0];

  if (part?.fit === 'fit_confirmed' && part.revision_label) {
    return line('ok', 'check', `${revisionName(part.revision_label)} fits`);
  }

  const trouble = part?.trouble;

  if (trouble?.kind === 'poor_fit') {
    return line('warn', 'warn', `${revisionName(trouble.revision_label)} fits poorly`);
  }

  if (trouble?.kind === 'failed') {
    return trouble.next_revision_label
      ? line(
          'warn',
          'warn',
          `${revisionName(trouble.revision_label)} failed, ${nextName(trouble.next_revision_label)} not tested`,
        )
      : line('bad', 'warn', 'Last print failed');
  }

  if (standing.failed_unknown_contents) {
    return line('bad', 'warn', 'Last print failed');
  }

  if (!standing.has_file) {
    return neutral('file', 'No file saved yet');
  }

  const good = standing.good_prints;

  if (good > 0) {
    const times = good === 1 ? 'once' : good === 2 ? 'twice' : `${good} times`;

    return neutral('check', `Printed ${times}`);
  }

  return otherPrintsLine(model, toConfirm) ?? sameFileLine(model) ?? notPrinted();
}

function wholeModelLine(model: ModelSummary, toConfirm: number): StatusLine {
  const { standing } = model;
  const needed = standing.needed_parts;

  if (needed === 0) {
    return neutral('parts', 'No needed parts');
  }

  if (standing.parts_fitting === needed) {
    return line('ok', 'check', 'All parts fit');
  }

  if (standing.parts_failed > 0) {
    return line('warn', 'warn', `${count(standing.parts_failed, 'part', 'parts')} failed`);
  }

  if (standing.failed_unknown_contents) {
    return line('bad', 'warn', 'Last print failed');
  }

  if (standing.parts_poor_fit > 0) {
    const poor = standing.parts_poor_fit;

    return line('warn', 'warn', `${poor} ${poor === 1 ? 'part fits' : 'parts fit'} poorly`);
  }

  if (!standing.has_file) {
    return neutral('file', 'No file saved yet');
  }

  return (
    printedPartsLine(model) ??
    otherPrintsLine(model, toConfirm) ??
    sameFileLine(model) ??
    notPrinted()
  );
}

/** Only when a Good or Partly good print exists; "Not printed yet" must never follow one. */
function printedPartsLine(model: ModelSummary): StatusLine | null {
  const { standing } = model;
  const printed = standing.parts_printed;
  const needed = standing.needed_parts;
  const unknownPlates = standing.plates_unknown_contents;

  const hasGoodPrint =
    standing.good_prints > 0 ||
    standing.last_result === 'partly_good' ||
    unknownPlates > 0 ||
    printed > 0;

  if (!hasGoodPrint) {
    return null;
  }

  if (printed >= needed) {
    return neutral(
      'check',
      standing.pieces_missing
        ? 'All parts printed at least once'
        : `${printed} of ${needed} parts printed`,
    );
  }

  if (unknownPlates === 0) {
    return neutral('check', `${printed} of ${needed} parts printed`);
  }

  if (printed === 0) {
    return neutral('q', 'Printed, parts unknown');
  }

  const plates = count(unknownPlates, 'plate', 'plates');

  return neutral('check', `${printed} of ${needed} parts printed, unknown for ${plates}`);
}

function otherPrintsLine(model: ModelSummary, toConfirm: number): StatusLine | null {
  // A print saved as "Don't know yet" still waits for its result.
  const waiting = toConfirm || Number(model.standing.last_result === 'unknown');

  if (waiting > 0) {
    return neutral('clock', `${count(waiting, 'print', 'prints')} to confirm`);
  }

  switch (model.standing.last_result) {
    case 'partly_good':
      return neutral('check', 'Partly good print');
    case 'cancelled':
      return neutral('x', 'Last print cancelled');
    default:
      return null;
  }
}

function sameFileLine(model: ModelSummary): StatusLine | null {
  const same = model.standing.same_file_as;

  if (same.length === 0) {
    return null;
  }

  const [first] = same;
  const [collection] = first.collections;
  const one = collection ? `in ${collection}` : first.model_name;
  const where = same.length > 1 ? `${same.length} other models` : one;

  return neutral('file', `Same file as ${where}`);
}

function notPrinted(): StatusLine {
  return neutral('clock', 'Not printed yet');
}
