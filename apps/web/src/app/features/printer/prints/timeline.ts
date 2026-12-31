/**
 * "What was seen" as rows and as two lanes, status and camera. A time without contact is named and
 * never filled in.
 */
import type { components } from '../../../core/api/generated/api';
import { formatTime, parseInstant } from '../../../core/format/instant';

type Schemas = components['schemas'];

export type Stretch = Schemas['StretchView'];

export type PrintPageData = Schemas['PrintPage'];

export interface TimelineRow {
  time: string;

  what: string;

  by: string;

  isGap: boolean;
}

export interface LanePiece {
  widthPct: number;

  isGap: boolean;
}

function clock(value: string | null | undefined): string {
  return formatTime(value) ?? 'Unknown';
}

function span(from: string | null, to: string | null): string {
  return to === null || clock(from) === clock(to) ? clock(from) : `${clock(from)} to ${clock(to)}`;
}

function changeText(values: Stretch['values']): string {
  const parts: string[] = [];

  if (values['nozzle_now_c']) {
    parts.push(
      `Nozzle dropped from ${values['nozzle_before_c']} °C to ${values['nozzle_now_c']} °C`,
    );
  }

  if (values['finish_now_at']) {
    const moved = `${clock(values['finish_before_at'])} to ${clock(values['finish_now_at'])}`;

    parts.push(`${parts.length ? 'finish' : 'Finish'} moved from ${moved}`);
  }

  return parts.join(', ') || 'A sudden change';
}

function stretchRow(stretch: Stretch): TimelineRow {
  const time = span(stretch.began_at, stretch.ended_at);
  const row = (what: string, by: string, isGap = false) => ({ time, what, by, isGap });

  switch (stretch.kind) {
    case 'status_gap':
      return row('Status not observed', 'No contact', true);
    case 'camera_gap':
      return row('Camera not observed', 'No pictures', true);
    case 'not_watched':
      return row('Nothing observed, Filamentry wasn’t watching', 'No contact', true);
    case 'paused':
      return row('Paused at the printer', 'Printer');
    case 'error_code':
      return row(`Error code ${stretch.values['code']}`, 'Printer');
    default:
      return row(changeText(stretch.values), 'Printer');
  }
}

function startRow(page: PrintPageData): TimelineRow {
  const { started_at: startedAt } = page.attempt;
  const time = page.start_is === 'range' ? span(page.started_after, startedAt) : clock(startedAt);
  const what = page.start_is === 'already_printing' ? 'First seen, already printing' : 'Started';

  return { time, what, by: 'Printer', isGap: false };
}

function endRow(page: PrintPageData): TimelineRow {
  const { state, ended_by: endedBy, end_seen: isSeen } = page.attempt;
  const words: Partial<Record<typeof state, string>> = {
    succeeded: 'finished',
    failed: 'failed',
    cancelled: 'cancelled',
  };
  const said = words[state] ?? 'ended, result unknown';
  const at =
    state !== 'succeeded' && page.progress_pct !== null
      ? ` at ${Math.round(page.progress_pct)} %`
      : '';
  const what = isSeen
    ? `${said[0].toUpperCase()}${said.slice(1)}${at}`
    : `First report after that: ${said}${at}`;

  return { time: clock(endedBy), what, by: 'Printer', isGap: false };
}

/** `hasAll`: every stretch is loaded, so the end can follow them. */
export function timelineRows(
  page: PrintPageData,
  stretches: readonly Stretch[],
  hasAll: boolean,
): TimelineRow[] {
  const rows = [startRow(page), ...stretches.map(stretchRow)];

  if (hasAll && page.attempt.state !== 'running') {
    rows.push(endRow(page));
  }

  return rows;
}

/** The pieces of one lane from the start to the end, or to the last status while it runs. */
export function lanePieces(
  page: PrintPageData,
  stretches: readonly Stretch[],
  lane: 'status' | 'camera',
): LanePiece[] {
  const start = parseInstant(page.attempt.started_at);
  const end = parseInstant(page.attempt.ended_by ?? page.last_seen_at);

  if (start === null || end === null || end <= start) {
    return [];
  }

  const kinds = [lane === 'status' ? 'status_gap' : 'camera_gap', 'not_watched'];
  const gaps = stretches
    .filter((stretch) => kinds.includes(stretch.kind))
    .map((stretch) => [
      parseInstant(stretch.began_at) ?? start,
      parseInstant(stretch.ended_at) ?? end,
    ]);
  const lastSeen = page.attempt.end_seen ? null : parseInstant(page.attempt.ended_after);

  // Between the last time it was seen and the first report after it, nobody saw anything.
  if (lastSeen !== null) {
    gaps.push([lastSeen, end]);
  }

  const pieces: LanePiece[] = [];
  let reached = start;

  const add = (until: number, isGap: boolean) => {
    if (until > reached) {
      pieces.push({ widthPct: ((until - reached) / (end - start)) * 100, isGap });
      reached = until;
    }
  };

  for (const [from, to] of gaps.sort((first, second) => first[0] - second[0])) {
    add(Math.min(from, end), false);
    add(Math.min(to, end), true);
  }

  add(end, false);

  return pieces;
}
