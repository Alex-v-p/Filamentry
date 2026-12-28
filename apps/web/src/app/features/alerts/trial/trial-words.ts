import { fillPath } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { durationWords } from '../../../shared/coverage/coverage-text';
import { alertLinks } from '../data/alert-links';

type Schema = components['schemas'];

export type Trial = Schema['TrialView'];
export type TrialPageData = Schema['TrialPage'];
export type Picture = Schema['TrialPictureOut'];
export type Label = Schema['TrialLabel'];
export type Mistake = Schema['TrialMistake'];
export type Figures = Schema['SensitivityFigures'];
export type Sensitivity = Schema['Sensitivity'];
export type Block = Schema['TrialBlock'];

export const TRIAL = alertLinks.trial;

export const LEVELS: Record<Sensitivity, string> = {
  low: 'Low',
  normal: 'Medium',
  high: 'High',
};

export const LABELS: Record<Label, string> = {
  nothing_wrong: 'Nothing wrong',
  loose_strands: 'Loose strands',
  lifted_corner: 'Lifted corner',
  part_moved: 'Part off the bed',
};

export const choices = (Object.keys(LABELS) as Label[]).map((value) => ({
  value,
  text: LABELS[value],
}));

export const BLOCKS: Record<Block, string> = {
  ai_off: 'Needs AI. Turn on “Use AI” in Settings.',
  not_set_up: 'Needs AI. Set up an AI node with a model that reads pictures.',
  no_answer: 'Needs AI. The model didn’t answer. Check the AI connection and try again.',
  no_picture_model: 'Needs AI. Set up a model that reads pictures.',
  sample_ai: 'The sample AI can’t check your own pictures.',
  too_few_labels: 'Label at least 50 pictures, including 3 failures.',
  too_few_failures: 'Needs 3 failures of at least 2 pictures each.',
  trial_runs: 'Wait until the trial is ready, or cancel it.',
  example_only: 'This is an example. Run a trial with your model first.',
  in_use: 'You use this now.',
  no_printer: 'Detection needs a printer with a camera.',
  no_camera: 'This printer has no camera.',
};

/** Explanations supplied with the drawn sample pictures (D7, C27). */
export function sampleExplanation(code: string | null): string | null {
  switch (code) {
    case 'corner_rose_slowly':
      return 'The corner lifted slowly.';
    case 'corner_out_of_view':
      return 'The lifted corner was out of view.';
    case 'behind_print_head':
      return 'The part moved behind the print head.';
    case 'window_light':
      return 'Light from the window.';
    default:
      return null;
  }
}

export function selectedLevel(trial: Trial, value?: string): Sensitivity {
  if (value === 'low' || value === 'normal' || value === 'high') {
    return value;
  }

  return (
    trial.result?.figures.find((figure) => figure.turn_on_blocked_by === 'in_use')?.sensitivity ??
    'normal'
  );
}

export function pictures(count: number): string {
  return count === 1 ? '1 picture' : `${count} pictures`;
}

export function these(count: number): string {
  return count === 1 ? 'this picture' : `these ${count} pictures`;
}

export function pictureUrl(trial: Trial, picture: Picture): string {
  return fillPath('/api/v1/ai/trial/{trial_id}/pictures/{picture_id}/file', {
    trial_id: trial.id,
    picture_id: picture.id,
  });
}

/** D7, "What a number may claim". The run that produced the result owns its attribution. */
export function trialWords(trial: Trial) {
  const { counts, result, expected_run_s, usual_gap_s } = trial;
  const example = trial.is_example || result?.run.sample === true;
  const own = trial.kind === 'own' && !example;
  const differentGap = usual_gap_s !== null && (usual_gap_s < 20 || usual_gap_s > 45);
  const rate = usual_gap_s !== null && usual_gap_s < 20 ? 'higher' : 'lower';
  const warning =
    own && differentGap
      ? `Counted as 30 s per picture. Yours are about ${usual_gap_s} s apart, ` +
        `so the real rate of false alarms is ${rate}.`
      : null;

  const counted = result ? result.checked + result.not_checked : null;

  return {
    example,
    own,
    model: example ? null : result?.run.model_version,
    where: example
      ? 'In the example trial'
      : own
        ? 'in your own pictures'
        : 'in the sample pictures',
    caution: own
      ? null
      : 'Not on your printer. Drawn sample pictures show how the trial works. ' +
        'They can’t tell you how well detection works on your camera.',
    estimate: expected_run_s === null ? null : `About ${durationWords(expected_run_s)}`,
    checked: result
      ? counted
        ? `Checked ${result.checked} of ${counted} pictures`
        : 'No pictures counted in this result'
      : null,
    notChecked: result ? `Not checked ${result.not_checked}` : null,
    skipped: `Skipped ${counts.skipped}`,
    leftOut: `Left out ${counts.left_out}`,
    notLabelled: `Not labelled ${counts.not_labelled}`,
    deleteTitle: own
      ? `Delete the trial and ${counts.pictures} pictures?`
      : 'Delete the result of the sample trial?',
    warning,
  };
}

export function found(count: number | null, total: number): string {
  if (!total) {
    return 'No failure in these pictures';
  }

  if (count === null) {
    return 'Unknown';
  }

  return `${count || 'None'} of ${total}`;
}

export function alarms(figures: Figures): string {
  const count = figures.false_alarms;

  if (!figures.fine_s) {
    const observed =
      count === null
        ? 'False alarm count unavailable.'
        : count === 1
          ? '1 false alarm.'
          : `${count || 'No'} false alarms.`;

    return `${observed} Hourly rate unavailable because no pictures labelled “Nothing wrong” were checked.`;
  }

  const rate = figures.false_alarms_per_hour;
  const time = durationWords(figures.fine_s);

  if (count === null) {
    return 'Unknown';
  }

  if (!count || rate === null) {
    return `${count || 'None'} in ${time}`;
  }

  const perHour = rate < 0.1 ? 'less than 0.1' : `about ${Number(rate.toFixed(1))}`;

  return `${count} in ${time}, ${perHour} an hour`;
}

export function countedWith(seconds: number): string {
  const count = { 30: 2, 60: 3, 120: 5 }[seconds];
  const rule = count ? `${count} pictures in a row` : durationWords(seconds);

  return `Counted with ${rule}, as set now.`;
}

// Reasons returned by trial runs. The shared print coverage formatter takes a full print.
export function reason(value: Schema['MissReason'] | null): string | null {
  switch (value) {
    case 'model_timeout':
      return 'the model answered too late';
    case 'model_unavailable':
      return 'the model didn’t answer';
    case 'invalid_reply':
    case 'unsupported_picture':
      return 'the answer couldn’t be used';
    case 'no_frame':
      return 'no camera picture';
    case 'ai_off':
      return 'AI was off';
    case 'no_picture_model':
      return 'no model that reads pictures';
    case 'not_run':
      return 'Filamentry wasn’t running';
    default:
      return null;
  }
}

export function detectionSaid(row: Mistake): string {
  const { not_checked, said_in, said_kind } = row;
  const total = row.pictures.length;
  const missed = not_checked === 1 ? '1 wasn’t checked.' : `${not_checked} weren’t checked.`;
  const tail = not_checked ? ` ${missed}` : '';

  if (row.sort === 'false_alarm') {
    return `Detection said: ${LABELS[row.kind].toLowerCase()}.`;
  }

  if (row.said === 'nothing_checked' || not_checked === total) {
    const why = reason(row.not_checked_reason);

    return why ? `Not checked, ${why}.` : 'Not checked.';
  }

  if (row.said === 'other_problem' && said_kind && said_in !== null) {
    const problem = LABELS[said_kind].toLowerCase();

    return `Detection said: ${problem}, in ${said_in} of ${total} pictures.${tail}`;
  }

  if (row.said === 'too_short' && said_in !== null) {
    return `Seen in ${said_in} of ${total} pictures, too short for an alert.${tail}`;
  }

  if (row.said === 'partly_checked' && said_in !== null) {
    return `Detection said: nothing wrong in ${pictures(said_in)}, ${missed}`;
  }

  return row.said === 'nothing_wrong' && !not_checked ? 'Detection said: nothing wrong.' : '';
}
