/** The sentences of Camera detection that depend on what the server says (C4, C22, C23, C44). */
import type { components } from '../../../core/api/generated/api';
import { formatDate, formatDateTime } from '../../../core/format/instant';

type Schemas = components['schemas'];

export type DetectionPageView = Schemas['DetectionPage'];

export type Sensitivity = Schemas['Sensitivity'];

export type SavedPrint = Schemas['SavedPrintOut'];

export const SENSITIVITY_WORDS: Record<Sensitivity, string> = {
  low: 'Low',
  normal: 'Medium',
  high: 'High',
};

export interface Block {
  heading: string;

  text: string;
}

/** What stands in the place of the settings (C23.9, C23.11, C23.16). Null: they show. */
export function settingsBlock(blockedBy: string | null): Block | null {
  switch (blockedBy) {
    case 'ai_off':
      return needsAi('AI is off, so prints are not checked.');
    case 'not_set_up':
      return needsAi('No AI computer is set up, so prints are not checked.');
    case 'test_failed':
    case 'no_picture_model':
      return {
        heading: 'No model that reads pictures',
        text: 'The AI computer has no model that can read pictures. Prints are not checked. Alerts from the printer still arrive.',
      };
    case 'no_camera':
      return {
        heading: 'This printer has no camera',
        text: 'Detection isn’t possible. You still get alerts from the printer’s status.',
      };
    case 'no_printer':
      return {
        heading: 'No printer',
        text: 'Detection needs a printer with a camera.',
      };
    default:
      return null;
  }
}

function needsAi(why: string): Block {
  return {
    heading: 'Camera detection needs AI',
    text: `${why} Alerts from the printer still arrive.`,
  };
}

export function watchWords(
  isOn: boolean,
  changedAt: string | null,
  source: DetectionPageView['source'],
): string {
  if (isOn && source === 'demo') {
    return 'On for the demo recording. Its findings come with the recording.';
  }

  if (isOn) {
    return 'Checks one picture every 30 s while something is printing.';
  }

  return changedAt
    ? `Off since ${formatDateTime(changedAt)}. Prints are not checked.`
    : 'Off. Prints are not checked.';
}

export function sensitivityWords(
  trial: DetectionPageView['trial'],
  sensitivity: Sensitivity,
): string {
  if (!trial || trial.failures_found === null || trial.false_alarms === null) {
    return 'Medium is the middle setting.';
  }

  const name = SENSITIVITY_WORDS[trial.sensitivity];
  const found = `${name} found ${trial.failures_found} of ${trial.failures} failures`;
  const alarms = `with ${trial.false_alarms} false alarm${trial.false_alarms === 1 ? '' : 's'}`;

  // The figures belong to one sensitivity; another one has none here.
  if (trial.sensitivity !== sensitivity) {
    return `The trial’s numbers are for ${name}.`;
  }

  if (trial.is_example) {
    return `In the example trial ${found}, ${alarms}. Sample numbers, not from your printer or your model.`;
  }

  // A run over the sample pictures tests the model, not the camera (C23.26).
  return trial.kind === 'sample'
    ? `${found} in drawn sample pictures. Not tried on your camera yet.`
    : `${found} in your own pictures, ${alarms}.`;
}

/** The title of the panel that leads to the trial with a result. */
export function trialTitle(trial: NonNullable<DetectionPageView['trial']>): string {
  if (trial.is_example) {
    return 'Example trial, with sample pictures';
  }

  return trial.kind === 'sample' ? 'Trial with sample pictures' : 'Your trial';
}

/** A real run over the sample pictures leaves the camera still to be tried. */
export function isSampleRun(trial: DetectionPageView['trial']): boolean {
  return trial !== null && !trial.is_example && trial.kind === 'sample';
}

export const PERSISTENCE = [
  { value: 30, text: '2 in a row' },
  { value: 60, text: '3 in a row' },
  { value: 120, text: '5 in a row' },
];

export function persistenceWords(seconds: number): string {
  if (seconds >= 120) {
    return 'Fewer false alarms. An alert comes about 2 min after the first picture.';
  }

  const pictures = seconds >= 60 ? 3 : 2;
  const wait = seconds >= 60 ? '1 min' : '30 s';

  return `One reflection isn’t enough. Now ${pictures} pictures in a row, ${wait}.`;
}

export function recentTime(seconds: number): string {
  return seconds >= 3600 ? `${seconds / 3600} h` : `${seconds / 60} min`;
}

const DAY_S = 86_400;

export const KEEP_CHOICES: { value: number; text: string }[] = [
  { value: DAY_S, text: '1 day' },
  { value: 7 * DAY_S, text: '7 days' },
  { value: 30 * DAY_S, text: '30 days' },
  // 0 stands for null, which a radio group can't hold.
  { value: 0, text: 'Until I delete them' },
];

export function keepWords(seconds: number | null): string {
  if (seconds === null) {
    return 'Up to 10 per alert, kept until you delete them.';
  }

  const days = Math.round(seconds / DAY_S);

  return `Up to 10 per alert, kept for ${days} day${days === 1 ? '' : 's'}.`;
}

export function megabytes(bytes: number): string {
  return `${Math.max(1, Math.round(bytes / 1_000_000))} MB`;
}

/** Why the row "Save pictures of my next print" can't be used (C44.14). */
export function saveBlockWords(blockedBy: Schemas['SaveBlock'] | null): string | null {
  switch (blockedBy) {
    case 'demo_pictures':
      return 'Needs your own printer. The recording only has demo pictures.';
    case 'no_printer':
      return 'Needs your own printer.';
    case 'no_camera':
      return 'This printer has no camera.';
    case 'disk_full':
      return 'Your server is almost full. Free some space first.';
    default:
      return null;
  }
}

export interface SavedBlock {
  heading: string;

  text: string;

  isSaving: boolean;

  /** Stopped before the print ended: said in the warning colour. */
  isStopped: boolean;
}

/** One saved print (C44.6, C44.7, C44.10, C44.11). Null while it still waits for its print. */
export function savedBlock(print: SavedPrint): SavedBlock | null {
  const pictures = `${print.pictures} picture${print.pictures === 1 ? '' : 's'}`;
  const named = print.name ? `${pictures} of ${print.name}` : pictures;
  const day = formatDate(`${print.last_day}T12:00:00Z`);
  const facts = `${megabytes(print.size_bytes)}, deleted on ${day}`;
  const base = { isSaving: false, isStopped: false };

  switch (print.state) {
    case 'waiting':
      return null;
    case 'saving':
      return {
        heading: 'Saving pictures of this print',
        text: `${pictures}, ${megabytes(print.size_bytes)} of ${megabytes(print.max_bytes)}. Deleted on ${day}.`,
        isSaving: true,
        isStopped: false,
      };
    case 'limit':
      return {
        ...base,
        heading: `Stopped at ${megabytes(print.max_bytes)}`,
        text: `${named} were saved. They are deleted on ${day}.`,
        isStopped: true,
      };
    case 'disk_full':
      return {
        ...base,
        heading: 'Stopped, your server is almost full',
        text: `${named} were saved. They are deleted on ${day}. Free some space to save more.`,
        isStopped: true,
      };
    default:
      return { ...base, heading: named, text: facts };
  }
}
