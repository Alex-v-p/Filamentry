/**
 * The notes under the headline while a print runs (D6, "Several notes"): a printer error, a possible
 * problem, a sudden change. Contact lost takes the others in as one sentence and stands alone.
 */
import { parseInstant } from '../../../core/format/instant';
import { shownMinutes } from '../../../core/format/duration';
import type { AlertData, PrinterPageData } from './page-types';
import { isEndedState } from './page-view';
import type { HeadlineState } from './print-headline';
import { celsius, clockTime } from './words';

export interface PrintNote {
  id: string;

  heading: string;

  body: string | null;

  /** Contact lost stands above the picture and has the button to Connection details. */
  isContactLost: boolean;
}

/** An alert with the number of pictures that showed it; 0 for the others. */
export interface NotedAlert {
  alert: AlertData;

  pictures: number;
}

export interface NoteInput {
  page: PrinterPageData;

  state: HeadlineState;

  alerts: readonly NotedAlert[];

  nowMs: number;
}

function number(value: unknown): number | null {
  return typeof value === 'number' ? value : null;
}

function text(value: unknown): string | null {
  return typeof value === 'string' ? value : null;
}

function openAlert(alerts: readonly NotedAlert[], category: string): NotedAlert | undefined {
  return alerts.find((one) => one.alert.category === category && one.alert.state !== 'closed');
}

function sentences(parts: readonly (string | null)[]): string {
  return parts.filter((part) => part !== null).join(' ');
}

function temperatureDrop(alert: AlertData): number | null {
  const before = number(alert.evidence['before_c']);
  const nozzle = number(alert.evidence['nozzle_c']);

  return before === null || nozzle === null ? null : Math.round(before - nozzle);
}

/** The camera sends nothing either. One that repeats a picture still answers. */
function isCameraGone(page: PrinterPageData): boolean {
  const camera = page.printer?.camera;

  return (
    !!camera &&
    camera.received_at !== null &&
    !camera.frozen &&
    !['fresh', 'unsupported'].includes(camera.state)
  );
}

function later(first: string, second: string | null | undefined): string {
  return (parseInstant(second) ?? 0) > (parseInstant(first) ?? 0) ? second! : first;
}

/** What the other notes would say, as sentences of the note about the lost contact. */
function takenIn(input: NoteInput, isWithoutCamera: boolean): (string | null)[] {
  const problem = notedProblem(input.alerts);
  const temperature = openAlert(input.alerts, 'temperature')?.alert;
  const drop = temperature ? temperatureDrop(temperature) : null;
  const finish = laterFinish(openAlert(input.alerts, 'finish_shifted')?.alert);
  const pictures =
    isWithoutCamera && problem?.pictures === 2
      ? 'The last two pictures'
      : `${problem?.pictures} pictures`;
  const title = problem?.alert.title ?? '';

  return [
    problem === null
      ? null
      : `${pictures} showed ${title.charAt(0).toLowerCase()}${title.slice(1)}, so go and look if you can.`,
    drop === null
      ? null
      : `Just before contact was lost, the nozzle had dropped ${drop} °C to ${celsius(number(temperature?.evidence['nozzle_c']))}.`,
    finish === null ? null : `The finish had moved from ${finish.from} to ${finish.to}.`,
  ];
}

/**
 * Only on the word of the server. A status that got old on this screen can also mean that the
 * page itself was asleep, so then the headline alone says "Status unknown".
 */
function contactLostNote(input: NoteInput): PrintNote | null {
  const { page, state } = input;
  const seenAt = page.last_known?.received_at;

  if (state !== 'status_lost' || seenAt === undefined) {
    return null;
  }

  if (isCameraGone(page)) {
    const since = clockTime(later(seenAt, page.printer?.camera.received_at));

    return {
      id: 'contact',
      heading: `No contact with the printer since ${since}`,
      body: sentences([
        'Both the status and the camera are gone. We can’t tell whether it is still printing.',
        ...takenIn(input, true),
        'Trying again every 30 s.',
      ]),
      isContactLost: true,
    };
  }

  return {
    id: 'contact',
    heading: `The printer stopped sending its status at ${clockTime(seenAt)}`,
    body: sentences([
      page.printer?.camera.state === 'fresh'
        ? 'The camera still works, so look there first.'
        : null,
      ...takenIn(input, false),
      'A lost connection doesn’t tell whether the print stopped. Trying again every 30 s.',
    ]),
    isContactLost: true,
  };
}

function errorNote(page: PrinterPageData, state: HeadlineState): PrintNote | null {
  if (page.error_code === null) {
    return null;
  }

  const stillPrints = state === 'printing' ? ' It still reports printing.' : '';

  return {
    id: 'error',
    heading: `The printer sent error code ${page.error_code}`,
    body: `Filamentry doesn’t know what it means. Look at the printer’s own screen.${stillPrints}`,
    isContactLost: false,
  };
}

/** One picture gives only the line under the picture; two or more give a note. */
function notedProblem(alerts: readonly NotedAlert[]): NotedAlert | null {
  const found = openAlert(alerts, 'visual_failure');

  return found && found.pictures >= 2 && found.alert.answer !== 'dismissed' ? found : null;
}

function problemNote(input: NoteInput): PrintNote | null {
  const found = notedProblem(input.alerts);

  if (found === null) {
    return null;
  }

  const { alert, pictures } = found;
  const doubt =
    input.state === 'printing'
      ? 'The printer still reports printing, and the camera can be wrong.'
      : 'The camera can be wrong.';
  const seen =
    alert.answer === 'confirmed' ? 'You saw it too.' : `${doubt} Go and look if you can.`;

  return {
    id: alert.id,
    heading: `${alert.title}, seen in ${pictures} pictures`,
    body: `Since ${clockTime(alert.started_at)}. ${seen}`,
    isContactLost: false,
  };
}

/** The finish in a sudden change only when it moved later. */
function laterFinish(alert: AlertData | undefined): { from: string; to: string } | null {
  const from = text(alert?.evidence['reference_at']);
  const to = text(alert?.evidence['finish_at']);
  const isLater = (parseInstant(to) ?? 0) > (parseInstant(from) ?? Infinity);

  return isLater && from !== null && to !== null
    ? { from: clockTime(from), to: clockTime(to) }
    : null;
}

function temperatureNote(input: NoteInput, alert: AlertData, finishText: string | null): PrintNote {
  const before = number(alert.evidence['before_c']);
  const drop = temperatureDrop(alert);
  const nozzle = input.page.printer?.nozzle_c;
  const live = nozzle?.state === 'fresh' ? (nozzle.value ?? null) : null;
  const startedAt = parseInstant(alert.started_at);

  if (alert.state === 'back') {
    return {
      id: alert.id,
      heading: live === null ? 'Nozzle back' : `Nozzle back at ${celsius(live)}`,
      body: `It dropped ${drop} °C to ${celsius(number(alert.evidence['nozzle_c']))} at ${clockTime(alert.started_at)}. This note goes after 60 s without another drop.`,
      isContactLost: false,
    };
  }

  const ago =
    startedAt === null ? '' : ` ${shownMinutes((input.nowMs - startedAt) / 1000)} min ago`;
  const now = live === null ? '' : `${celsius(live)} now, `;

  return {
    id: alert.id,
    heading: `Nozzle dropped ${drop} °C. Go and look if you can.`,
    body: sentences([`${now}${celsius(before)}${ago}.`, finishText]),
    isContactLost: false,
  };
}

function changeNote(input: NoteInput): PrintNote | null {
  const temperature = openAlert(input.alerts, 'temperature')?.alert;
  const finish = openAlert(input.alerts, 'finish_shifted')?.alert;
  const moved = laterFinish(finish);

  if (temperature) {
    const also = moved ? `The finish also moved from ${moved.from} to ${moved.to}.` : null;

    return temperatureNote(input, temperature, also);
  }

  if (!finish || !moved) {
    return null;
  }

  return { id: finish.id, heading: finish.title, body: finish.detail, isContactLost: false };
}

export function printNotes(input: NoteInput): PrintNote[] {
  const lost = contactLostNote(input);

  if (lost) {
    return [lost];
  }

  // The notes are about a print that runs, and the app has to be reached to know it. An alert of the
  // camera can still be open after the end; the error code is a fact of the ended print then.
  const isOver = input.page.headline === null || isEndedState(input.state);

  if (isOver || input.state === 'app_not_reached') {
    return [];
  }

  const notes = [errorNote(input.page, input.state), problemNote(input), changeNote(input)];

  return notes.filter((note) => note !== null);
}
