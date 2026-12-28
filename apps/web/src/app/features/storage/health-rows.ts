/* The rows of "System health" (docs/design/D9.md, "Health"). A part that is off by choice is grey. */
import type { components } from '../../core/api/generated/api';
import { formatAge } from '../../core/format/age';
import { formatTime, localDay } from '../../core/format/instant';
import { printerLine } from '../../core/status/short-lines';
import { momentText } from '../../core/status/words';
import type { StatusKind } from '../../shared/ui/feedback';
import type { IconName } from '../../shared/ui/icon/icons';

export type Health = components['schemas']['HealthOut'];

export interface HealthRow {
  name: string;

  detail: string;

  kind: StatusKind;

  icon: IconName;

  words: string;
}

/** What other answers add; missing while they aren't loaded. */
export interface HealthContext {
  source?: components['schemas']['PrinterSource'];

  ai?: components['schemas']['StatusOut'];

  folderCount?: number;

  nowMs: number;
}

type State = Pick<HealthRow, 'kind' | 'icon' | 'words'>;

const WORKING: State = { kind: 'ok', icon: 'check', words: 'Working' };

const NOT_DONE: Record<components['schemas']['WaitingWork'], string> = {
  printer: 'Nobody watches the printer: no new status, prints or alerts.',
  files: 'New files wait.',
  ai: 'AI waits.',
};

export function healthRows(health: Health, context: HealthContext): HealthRow[] {
  return [
    { name: 'Filamentry', detail: `Version ${health.version}`, ...WORKING },
    workerRow(health.worker, context.nowMs),
    // When the database is away, there is no health answer at all.
    { name: 'Database', detail: 'Up to date', ...WORKING },
    foldersRow(health.offline_folders, context),
    printerRow(health.printer, context),
    aiRow(health.ai, context),
  ];
}

/** "17:58" today, with the day when it is earlier. */
function since(value: string, nowMs: number): string {
  const today = localDay(new Date(nowMs).toISOString());

  return localDay(value) === today ? (formatTime(value) ?? '') : momentText(value, nowMs);
}

function workerRow(worker: Health['worker'], nowMs: number): HealthRow {
  const name = 'Background work';

  if (worker.state === 'unknown') {
    return { name, detail: 'No sign from it yet.', kind: 'warn', icon: 'warn', words: 'Unknown' };
  }

  if (worker.state === 'stopped') {
    const stopped = worker.stopped_at ? `Stopped at ${since(worker.stopped_at, nowMs)}.` : '';
    const parts = worker.not_done.map((work) => NOT_DONE[work]);
    const detail = [stopped, ...parts, 'Restart Filamentry on the server.']
      .filter((sentence) => sentence)
      .join(' ');

    return { name, detail, kind: 'bad', icon: 'x', words: 'Stopped' };
  }

  const jobs = worker.waiting_jobs;
  const noun = jobs === 1 ? 'job' : 'jobs';
  const waiting = jobs === 0 ? 'Nothing waiting.' : `${jobs} ${noun} waiting`;

  return {
    name,
    detail: `Reads files, watches the printer, sends alerts and runs AI. ${waiting}`,
    ...WORKING,
  };
}

function foldersRow(
  offline: Health['offline_folders'],
  { folderCount, nowMs }: HealthContext,
): HealthRow {
  const name = 'Watched folders';

  if (offline.length === 0) {
    if (folderCount === undefined) {
      return { name, detail: '', kind: 'warn', icon: 'warn', words: 'Unknown' };
    }

    if (folderCount === 0) {
      return { name, detail: '', kind: 'none', icon: 'info', words: 'No watched folder' };
    }

    return { name, detail: '', ...WORKING };
  }

  const detail = offline
    .map((folder) =>
      folder.since
        ? `${folder.name} is offline since ${since(folder.since, nowMs)}.`
        : `${folder.name} is offline.`,
    )
    .join(' ');

  return { name, detail, kind: 'warn', icon: 'nolink', words: `${offline.length} offline` };
}

function printerRow(printer: Health['printer'], { source, nowMs }: HealthContext): HealthRow {
  const name = 'Printer connection';
  const chosen = source && source !== 'off' ? printerLine(source, null) : '';

  switch (printer.state) {
    case 'working':
      return { name, detail: chosen, ...WORKING };

    case 'off':
      return { name, detail: chosen, kind: 'none', icon: 'info', words: 'Off' };

    case 'paused': {
      const until = formatTime(printer.paused_until);
      const words = until ? `Paused until ${until}` : 'Paused';

      return { name, detail: chosen, kind: 'none', icon: 'clock', words };
    }

    case 'lost': {
      const detail = printer.since ? `last seen ${since(printer.since, nowMs)}` : '';

      return { name, detail, kind: 'warn', icon: 'nolink', words: 'Status unknown' };
    }

    case 'no_free_connection':
      return {
        name,
        detail: 'The printer has no free connection',
        kind: 'warn',
        icon: 'nolink',
        words: 'Status unknown',
      };

    case 'no_answer':
      return { name, detail: chosen, kind: 'warn', icon: 'nolink', words: 'No answer' };

    default:
      return { name, detail: chosen, kind: 'warn', icon: 'warn', words: 'Unknown' };
  }
}

function aiRow(link: Health['ai'], { ai, nowMs }: HealthContext): HealthRow {
  const name = 'AI';

  switch (link.state) {
    case 'working': {
      const age = formatAge(ai?.checked_at, nowMs);
      const detail = ai ? [ai.name, age && `checked ${age}`].filter(Boolean).join(', ') : '';

      return { name, detail, ...WORKING };
    }

    case 'off':
      return { name, detail: '', kind: 'none', icon: 'info', words: 'Off' };

    case 'lost': {
      const detail = link.since ? `No answer since ${since(link.since, nowMs)}` : 'No answer';

      return { name, detail, kind: 'warn', icon: 'nolink', words: 'Can’t be reached' };
    }

    case 'no_answer':
      return { name, detail: '', kind: 'warn', icon: 'nolink', words: 'No answer' };

    default:
      return { name, detail: '', kind: 'warn', icon: 'warn', words: 'Unknown' };
  }
}
