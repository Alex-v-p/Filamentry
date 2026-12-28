/**
 * Codes to words (docs/design/D7.md, boards C19, C20 and C39). Titles and texts of alerts come
 * from the server; only states, buttons, kinds and icons are worded here.
 */
import { formatTime, localDay } from '../../../core/format/instant';
import type { IconName } from '../../../shared/ui/icon/icons';
import type {
  AlertCategory,
  AlertKind,
  InboxAction,
  InboxOutcome,
  InboxRow,
  InboxStatus,
  Watched,
} from '../data/alert-types';
import { settingsBlock } from '../detection/detection-words';

export function keepAlertUnits(text: string): string {
  return text.replace(/(\d) (?=(?:%|°C|g\b|kg\b|mm\b|s\b|min\b|h\b))/g, '$1\u00a0');
}

export type Tone = 'ok' | 'warn' | 'bad' | 'none';

export interface Mark {
  icon: IconName;
  tone: Tone;
}

export interface StateWords extends Mark {
  words: string;
}

/** `name` as on "Which alerts you get"; `short` in the filter chip. */
export const KIND_WORDS: Record<AlertKind, { name: string; short: string }> = {
  possible_problem: { name: 'Possible problem on camera', short: 'possible problem' },
  printer_failure: { name: 'Failure reported by the printer', short: 'failure' },
  needs_attention: { name: 'Printer needs you', short: 'needs you' },
  temperature: { name: 'Unusual temperature', short: 'temperature' },
  camera: { name: 'Camera lost or back', short: 'camera' },
  status: { name: 'Printer status lost or back', short: 'status' },
  hours: { name: 'Finish outside your hours', short: 'finish' },
  filament: { name: 'Filament for the plan', short: 'filament' },
  ended: { name: 'Print ended', short: 'ended' },
  folders: { name: 'Folder out of reach', short: 'folders' },
};

const state = (words: string, icon: IconName, tone: Tone = 'none'): StateWords => ({
  words,
  icon,
  tone,
});

/** These say all there is to say, whatever the problem itself does. */
const OWN_STATUS: Partial<Record<InboxStatus, StateWords>> = {
  muted: state('Muted', 'bell'),
  paused_watching: state('You paused watching', 'eye'),
  no_longer_watched: state('No longer watched', 'eye'),
  saw_it_too: state('You saw it too', 'check', 'warn'),
  looks_fine: state('Looks fine', 'check', 'ok'),
  not_reviewed: state('Not reviewed', 'eye'),
  back: state('Back, still open', 'clock'),
  result_noted: state('You noted the result', 'check', 'ok'),
};

const OUTCOMES: Record<InboxOutcome, StateWords> = {
  result_not_noted: state('Result not noted', 'q', 'bad'),
  needs_you: state('Needs you', 'printer', 'warn'),
  still_low: state('Still low', 'warn', 'warn'),
  unknown_now: state('Unknown now', 'q'),
  still_lost: state('Still lost', 'nolink'),
  lost_again: state('Lost again', 'nolink'),
  outside_your_hours: state('Outside your hours', 'clock', 'warn'),
  no_action_needed: state('No action needed', 'check', 'ok'),
  does_not_fit: state('Doesn’t fit', 'spool', 'warn'),
  your_reminder: state('Your reminder', 'scale'),
  cancelled: state('Cancelled', 'x'),
  camera_back: state('Camera is back', 'cam', 'ok'),
  status_back: state('Status is back', 'check', 'ok'),
  normal_again: state('Normal again', 'check', 'ok'),
  went_on: state('It went on', 'check', 'ok'),
  fits_again: state('Fits again', 'check', 'ok'),
  print_ended: state('The print ended', 'clock'),
  weighed: state('Weighed', 'check', 'ok'),
  confirmed: state('Confirmed', 'check', 'ok'),
  planned: state('Planned', 'check', 'ok'),
  kept_out: state('Kept out', 'check'),
  no_longer_fits: state('No longer fits', 'x'),
};

const LAST_RESORT: Partial<Record<InboxStatus, StateWords>> = {
  to_confirm: state('To confirm', 'q', 'warn'),
  to_look_at: state('To look at', 'eye', 'warn'),
  closed_by_itself: state('Ended', 'check'),
};

/** The words behind a row. Null: nothing to add. */
export function rowState(row: Pick<InboxRow, 'status' | 'outcome'>): StateWords | null {
  return (
    OWN_STATUS[row.status] ??
    (row.outcome ? OUTCOMES[row.outcome] : (LAST_RESORT[row.status] ?? null))
  );
}

const ICONS: Record<AlertCategory, Mark> = {
  visual_failure: { icon: 'warn', tone: 'warn' },
  printer_failure: { icon: 'x', tone: 'bad' },
  needs_attention: { icon: 'printer', tone: 'warn' },
  camera_interrupted: { icon: 'camoff', tone: 'none' },
  telemetry_interrupted: { icon: 'nolink', tone: 'none' },
  temperature: { icon: 'warn', tone: 'warn' },
  finish_shifted: { icon: 'clock', tone: 'warn' },
  visit_moved: { icon: 'clock', tone: 'warn' },
  low_stock: { icon: 'spool', tone: 'warn' },
  print_finished: { icon: 'check', tone: 'ok' },
  print_ended_unknown: { icon: 'q', tone: 'none' },
  print_cancelled: { icon: 'x', tone: 'none' },
  folder_out_of_reach: { icon: 'nolink', tone: 'none' },
};

export function rowMark(row: Pick<InboxRow, 'category' | 'outcome' | 'action'>): Mark {
  // Your own reminder has the scale.
  if (row.action === 'weigh_spool' || row.outcome === 'weighed') {
    return { icon: 'scale', tone: 'none' };
  }

  if (row.outcome === 'no_action_needed' && ICONS[row.category].icon === 'clock') {
    return { icon: 'clock', tone: 'none' };
  }

  return ICONS[row.category];
}

export function actionWords(row: Pick<InboxRow, 'action' | 'action_subject'>): string | null {
  if (!row.action) {
    return null;
  }

  if (row.action === 'weigh_spool') {
    const name = row.action_subject?.name;

    // The spool's label starts with its colour or material; its first word is enough on a button.
    return name ? `Weigh ${name.split(' ')[0]}` : 'Weigh the spool';
  }

  return ACTION_WORDS[row.action];
}

const ACTION_WORDS: Record<Exclude<InboxAction, 'weigh_spool'>, string> = {
  review: 'Review',
  note_result: 'Note the result',
  say_how_it_went: 'Say how it went',
  enter_filament: 'Enter filament used',
  confirm_print: 'Confirm the print',
  show_print: 'Show the print',
  open_printer: 'Open printer',
  connection_details: 'Connection details',
  open_plan: 'Open plan',
  see_fixes: 'See the fixes',
  see_new_plan: 'See the new plan',
};

/** "until tomorrow 07:00", "until this print ends", "until you turn it on". */
export function mutedUntilWords(
  muted: { until: string | null; until_attempt_id: string | null },
  today: string = localDay(new Date().toISOString())!,
): string {
  if (muted.until_attempt_id) {
    return 'until this print ends';
  }

  if (!muted.until) {
    return 'until you turn it on';
  }

  const time = formatTime(muted.until);
  const day = localDay(muted.until)!;

  return day > today && time === '07:00' ? 'until tomorrow 07:00' : `until ${time}`;
}

export function alertKindCount({ kinds, muted, detection }: Watched) {
  const cameraOff = !detection.is_on && !muted.some((one) => one.kind === 'possible_problem');

  return { on: kinds - muted.length - Number(cameraOff), cameraOff };
}

export function kindsWords(watched: Watched, today?: string): { title: string; lines: string[] } {
  const { kinds, muted } = watched;
  const { on, cameraOff } = alertKindCount(watched);
  const lines: string[] = [];

  if (muted.length === 1) {
    const [one] = muted;

    lines.push(`“${KIND_WORDS[one.kind].name}” is muted ${mutedUntilWords(one, today)}.`);
  } else if (muted.length > 1) {
    lines.push(`${muted.length} are muted.`);
  }

  if (cameraOff) {
    const blockedBy = watched.detection.blocked_by;
    const block = settingsBlock(blockedBy);

    if (blockedBy === 'ai_off') {
      lines.push('Needs AI, which is off.');
    } else if (block) {
      lines.push(`${block.heading}.`);
    } else {
      lines.push('Possible problem on camera needs detection, which is off.');
    }
  }

  if (on === kinds) {
    return {
      title: `All ${kinds} kinds are on.`,
      lines: ['They appear only here, in Filamentry.'],
    };
  }

  return { title: `${on} of ${kinds} kinds are on`, lines };
}
