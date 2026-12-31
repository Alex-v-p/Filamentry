import type { components } from '../../../core/api/generated/api';
import { formatTime } from '../../../core/format/instant';

type Schemas = components['schemas'];

export type PrintCheck = Schemas['PrintCheckOut'];
export type CheckedProblem = Schemas['CheckedProblem'];

const TITLES: Record<Schemas['PrintCheckTitle'], string> = {
  no_printer: 'I can’t tell, no printer is connected',
  printer_failure: 'The printer reports a failure',
  nothing_printing: 'Nothing is printing',
  no_contact: 'I can’t tell, there is no contact',
  printer_unknown: 'I can’t tell what the printer does',
  paused: 'The printer reports a pause',
  possible_problem: 'Possibly, have a look',
  only_camera: 'I only see the camera',
  no_picture: 'I can’t tell, there is no picture',
  old_picture: 'I can’t tell from the last picture',
  not_checked: 'I can’t tell, this print isn’t checked',
  checking_stopped: 'I can’t tell what happens now',
  something_seen: 'Something in the checked pictures',
  nothing_new: 'Nothing new',
  nothing_seen: 'Nothing seen so far',
};

const STATUS: Record<Schemas['PrinterSays'], string> = {
  printing: 'printing',
  paused: 'a pause',
  failed: 'a failure',
  idle: 'nothing printing',
  unknown: 'an unknown state',
  connecting: 'connecting',
  not_watching: 'not watching',
};

const PROBLEMS: Readonly<Record<string, string>> = {
  loose_strands: 'possible loose strands',
  lifted_corner: 'a possible lifted corner',
  part_moved: 'a part possibly off the bed',
};

export function printCheckTitle(check: PrintCheck): string {
  const { title, coverage } = check;
  const time = formatTime(check.nothing_new_since);

  if (title === 'nothing_new' && time) {
    return `Nothing new since ${time}`;
  }

  if (title === 'not_checked' && printHasEnded(check)) {
    return 'This print wasn’t checked';
  }

  if (title === 'something_seen' && coverage?.reached_without_alert === 1) {
    return 'Something in 1 picture';
  }

  if (title === 'nothing_seen') {
    if (coverage?.last_checked_at && coverage.percent !== null) {
      return coverage.end_known ? 'Nothing seen in the checked pictures' : TITLES[title];
    }

    return TITLES.not_checked;
  }

  return TITLES[title];
}

export function printHasEnded(check: PrintCheck): boolean {
  return (
    check.ended !== null || check.printer.ended_at !== null || check.coverage?.end_known === true
  );
}

export function ownerPrintReport(check: PrintCheck): string | null {
  const { ended, printer } = check;
  if (!ended || printer.says !== 'unknown' || printer.last_status_at !== null) {
    return null;
  }

  const result = ended.owner_result
    ? {
        good: 'Good',
        partly_good: 'Partly good',
        failed: 'Failed',
        cancelled: 'Cancelled',
        unknown: 'Result unknown',
      }[ended.owner_result]
    : { finished: 'Finished', failed: 'Failed', cancelled: 'Cancelled', unknown: null }[
        ended.result
      ];
  if (!result) {
    return null;
  }

  const time = formatTime(ended.first_after_at);

  return time && ended.end_seen ? `${result} at ${time}.` : `${result}.`;
}

export function printerReport(check: PrintCheck): string | null {
  if (check.ended) {
    if (ownerPrintReport(check)) {
      return null;
    }

    const percent = check.printer.says === 'failed' ? check.printer.percent : null;

    return endedReport(check.ended, percent);
  }

  if (printHasEnded(check)) {
    return null;
  }

  const { printer } = check;

  if (check.title === 'no_printer') {
    return 'No printer is connected.';
  }

  if (
    printer.says === 'unknown' ||
    printer.says === 'connecting' ||
    printer.says === 'not_watching'
  ) {
    return 'Filamentry doesn’t know whether something is printing.';
  }

  const time = formatTime(printer.last_status_at);
  const progress =
    printer.percent === null || (printer.says !== 'printing' && printer.says !== 'failed')
      ? ''
      : `, ${printer.percent} %`;
  const report = `${STATUS[printer.says]}${progress}`;

  if (!printer.is_fresh) {
    return time ? `At ${time} the printer reported ${report}.` : 'The printer’s status is unknown.';
  }

  return `The printer reports ${report}.`;
}

function endedReport(ended: Schemas['EndedPrint'], percent: number | null): string {
  if (ended.result === 'unknown') {
    return ended.end_seen ? 'Result unknown.' : 'Its end wasn’t seen, result unknown.';
  }

  const time = formatTime(ended.first_after_at);
  const title = { finished: 'Finished', failed: 'Failed', cancelled: 'Cancelled' }[ended.result];
  const progress = ended.result === 'failed' && percent !== null ? ` at ${percent} %` : '';

  if (!time) {
    const when = ended.end_seen ? '' : ' Its end wasn’t seen.';

    return `${title}${progress}.${when}`;
  }

  const when = ended.end_seen ? 'at' : 'before';

  return `${title}${progress}${progress ? ',' : ''} ${when} ${time}.`;
}

export function problemWords(problem: CheckedProblem, earlier: boolean): string {
  const what = PROBLEMS[problem.kind] ?? 'a possible problem';
  const when = formatTime(problem.last_seen_at);
  const handling = {
    open: '',
    marked_as_seen: ', not answered',
    saw_it_too: ', you saw it too',
    looks_fine: ', you said it looks fine',
  }[problem.handling];

  if (problem.is_in_newest_check && problem.handling === 'saw_it_too') {
    return `Still there at ${when}: ${what}${handling}`;
  }

  return `${earlier ? 'Earlier: ' : ''}${what}${when ? ` at ${when}` : ''}${handling}`;
}
