/**
 * The notes under the headline while a print runs (D6, "Several notes"): a printer error, a possible
 * problem, a sudden change. Contact lost takes the others in as one sentence and stands alone.
 */
import { parseInstant } from '../../../core/format/instant';
import { shownMinutes } from '../../../core/format/duration';
import type { AlertData, PrinterPageData } from './page-types';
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

function temperatureDrop(alert: AlertData): number | null {
  const before = number(alert.evidence['before_c']);
  const nozzle = number(alert.evidence['nozzle_c']);

  return before === null || nozzle === null ? null : Math.round(before - nozzle);
}

function contactLostNote(input: NoteInput): PrintNote | null {
  const seenAt = input.page.last_known?.received_at;

  if (input.state !== 'status_lost' || seenAt === undefined) {
    return null;
  }

  const camera = input.page.printer?.camera;
  const isCameraLive = camera?.state === 'fresh';
  const temperature = openAlert(input.alerts, 'temperature')?.alert;
  const drop = temperature ? temperatureDrop(temperature) : null;
  const sentences = [
    isCameraLive ? 'The camera still works, so look there first.' : null,
    drop === null
      ? null
      : `Just before contact was lost, the nozzle had dropped ${drop} °C to ${celsius(number(temperature?.evidence['nozzle_c']))}.`,
    'A lost connection doesn’t tell whether the print stopped. Trying again every 30 s.',
  ];

  return {
    id: 'contact',
    heading: `The printer stopped sending its status at ${clockTime(seenAt)}`,
    body: sentences.filter((sentence) => sentence !== null).join(' '),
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

/** One picture gives only the line under the picture; two or more give this note. */
function problemNote(alerts: readonly NotedAlert[]): PrintNote | null {
  const found = openAlert(alerts, 'visual_failure');

  if (!found || found.pictures < 2 || found.alert.answer === 'dismissed') {
    return null;
  }

  const { alert, pictures } = found;
  const seen =
    alert.answer === 'confirmed'
      ? 'You saw it too.'
      : 'The printer still reports printing, and the camera can be wrong. Go and look if you can.';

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
    body: [`${now}${celsius(before)}${ago}.`, finishText].filter((part) => part !== null).join(' '),
    isContactLost: false,
  };
}

function changeNote(input: NoteInput): PrintNote | null {
  const temperature = openAlert(input.alerts, 'temperature')?.alert;
  const finish = openAlert(input.alerts, 'finish_shifted')?.alert;
  const later = laterFinish(finish);

  if (temperature) {
    const also = later ? `The finish also moved from ${later.from} to ${later.to}.` : null;

    return temperatureNote(input, temperature, also);
  }

  if (!finish || !later) {
    return null;
  }

  return { id: finish.id, heading: finish.title, body: finish.detail, isContactLost: false };
}

export function printNotes(input: NoteInput): PrintNote[] {
  const lost = contactLostNote(input);

  if (lost) {
    return [lost];
  }

  // What the alerts say is about the print that runs, and the app has to be reached to know it.
  if (input.page.headline === null || input.state === 'app_not_reached') {
    return [];
  }

  const notes = [errorNote(input.page, input.state), problemNote(input.alerts), changeNote(input)];

  return notes.filter((note) => note !== null);
}
