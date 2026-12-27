/**
 * The facts of the details drawer, by kind (board C19). Only what the server says; a value that
 * isn't known reads "Unknown", never 0.
 */
import { formatTime } from '../../../core/format/instant';
import { durationWords } from '../../../shared/coverage/coverage-text';
import type { InboxDetail, InboxPeriod } from '../data/alert-types';

export interface Fact {
  name: string;
  value: string;
}

export interface Facts {
  rows: Fact[];

  /** What the owner should know about these facts. */
  notes: string[];
}

const ORDINALS = ['First', 'Second', 'Third', 'Fourth'];

export function factsOf(alert: InboxDetail): Facts {
  // Once the owner noted the result, the grams are there.
  const used = (unknown: string) => (alert.result_noted ? 'In your noted result' : unknown);

  switch (alert.category) {
    case 'camera_interrupted':
      return {
        rows: [...periodRows(alert), ...printRow(alert, 'During')],
        notes: [
          'Why it stopped is unknown. If it happens often, check the Wi-Fi near the printer.',
          ...unwatchedNotes(alert),
        ],
      };
    case 'telemetry_interrupted':
      return {
        rows: [...periodRows(alert), ...printRow(alert, 'During')],
        notes: [
          'A lost connection doesn’t tell whether a print stopped.',
          ...unwatchedNotes(alert),
        ],
      };
    case 'temperature':
      return temperatureFacts(alert);
    case 'needs_attention':
      return {
        rows: [
          { name: 'Paused', value: pausedAt(alert) },
          ...printRow(alert, 'Print'),
          { name: 'Why', value: 'Not said by the printer' },
        ],
        notes: ['Look at the printer’s own screen. Filamentry can’t continue the print.'],
      };
    case 'printer_failure':
      return {
        rows: [
          { name: 'Reported', value: atPercent(alert, alert.started_at) },
          { name: 'Filament used', value: used('Unknown') },
        ],
        notes: alert.result_noted
          ? []
          : ['Your spools and plan stay as they are until you note the result.'],
      };
    case 'finish_shifted':
    case 'visit_moved':
      return { rows: finishRows(alert), notes: [] };
    case 'low_stock':
      return filamentFacts(alert);
    case 'print_finished': {
      const duration = numberOf(alert, 'duration_s');

      return {
        rows: [
          { name: 'Finished', value: time(alert.started_at) },
          { name: 'Took', value: duration === null ? 'Unknown' : durationWords(duration) },
          { name: 'Filament used', value: used('Unknown until you confirm it') },
        ],
        notes: [],
      };
    }
    case 'print_ended_unknown':
      return {
        rows: [
          ...printRow(alert, 'Print'),
          { name: 'Last seen', value: atPercent(alert, textOf(alert, 'last_printing_at')) },
          { name: 'Seen idle', value: time(textOf(alert, 'seen_at')) },
          { name: 'Filament used', value: used('Unknown until you say how it went') },
        ],
        notes: ['It ended while there was no contact. That doesn’t mean it failed.'],
      };
    case 'print_cancelled':
      return {
        rows: [
          { name: 'Cancelled', value: atPercent(alert, alert.started_at) },
          { name: 'Counted as failed', value: 'No' },
          { name: 'Filament used', value: used('Unknown until you enter it') },
        ],
        notes: ['This entry is only for your information. It gives no number on the bell.'],
      };
    default:
      return { rows: [], notes: [] };
  }
}

function time(value: string | null): string {
  return formatTime(value) ?? 'Unknown';
}

function numberOf(alert: InboxDetail, name: string): number | null {
  const value = alert.facts[name];

  return typeof value === 'number' ? value : null;
}

function textOf(alert: InboxDetail, name: string): string | null {
  const value = alert.facts[name];

  return typeof value === 'string' ? value : null;
}

function degrees(value: number | null): string {
  return value === null ? 'Unknown' : `${Math.round(value)} °C`;
}

function atPercent(alert: InboxDetail, at: string | null): string {
  const percent = numberOf(alert, 'progress_pct');

  return percent === null ? time(at) : `${time(at)}, at ${Math.round(percent)} %`;
}

function pausedAt(alert: InboxDetail): string {
  return atPercent(alert, alert.shown_periods.at(-1)?.started_at ?? alert.started_at);
}

function printRow(alert: InboxDetail, name: string): Fact[] {
  const print = alert.subjects.find((subject) => subject.kind === 'attempt');

  return print ? [{ name, value: print.name }] : [];
}

/** "18:16 to 18:26, 10 min", or "Since 18:31" while it goes on. */
function periodRows({ shown_periods: periods }: InboxDetail): Fact[] {
  return periods.map((period, index) => ({
    name:
      period.ended_at === null
        ? 'Now'
        : periods.length === 1
          ? 'Lost'
          : `${ORDINALS[index] ?? `Time ${index + 1}`} time`,
    value: periodWords(period),
  }));
}

function periodWords({ started_at, ended_at, unwatched }: InboxPeriod): string {
  if (ended_at === null) {
    return `Since ${time(started_at)}`;
  }

  // Time in which Filamentry itself wasn't running isn't part of the duration.
  const gaps = unwatched.reduce((sum, gap) => sum + seconds(gap.began_at, gap.ended_at), 0);
  const lasted = durationWords(seconds(started_at, ended_at) - gaps);

  return `${time(started_at)} to ${time(ended_at)}, ${lasted}`;
}

function seconds(from: string, to: string): number {
  return (Date.parse(to) - Date.parse(from)) / 1000;
}

function unwatchedNotes({ shown_periods: periods }: InboxDetail): string[] {
  return periods
    .flatMap((period) => period.unwatched)
    .map(
      (gap) =>
        `Filamentry wasn’t running from ${time(gap.began_at)} to ${time(gap.ended_at)}, ` +
        'not counted.',
    );
}

function temperatureFacts(alert: InboxDetail): Facts {
  const back = numberOf(alert, 'back_c');
  const backAt = alert.shown_periods.at(-1)?.ended_at ?? null;

  return {
    rows: [
      { name: 'Before', value: degrees(numberOf(alert, 'before_c')) },
      { name: 'Lowest seen', value: degrees(numberOf(alert, 'nozzle_c')) },
      ...(back === null ? [] : [{ name: 'Back', value: `${degrees(back)} at ${time(backAt)}` }]),
      { name: 'Cause', value: 'Unknown' },
    ],
    notes: ['This is an example rule, not a limit set by the printer’s maker.'],
  };
}

function finishRows(alert: InboxDetail): Fact[] {
  const finishes = (alert.facts['finishes'] ?? []) as { finish_at: string }[];
  const until = textOf(alert, 'window_end_at');
  const needed = textOf(alert, 'needed_at');
  const rows = finishes.map((finish, index) => ({
    name: index === 0 ? 'First expected' : index === finishes.length - 1 ? 'Now' : 'Then',
    value: time(finish.finish_at),
  }));

  if (!finishes.length && needed) {
    rows.push({ name: 'Expected', value: time(needed) });
  }

  if (until) {
    rows.push({ name: 'You swap plates', value: `Until ${time(until)}` });
  }

  if (alert.facts['fits'] === true) {
    rows.push({ name: 'Effect', value: 'None' });
  }

  return rows;
}

function filamentFacts(alert: InboxDetail): Facts {
  if (alert.action === 'weigh_spool' || alert.facts['ended'] === 'weighed') {
    return {
      rows: printRow(alert, 'After'),
      notes: ['You asked for this in the planner.'],
    };
  }

  const plates = ((alert.facts['plates'] ?? []) as { name: string | null }[])
    .map((plate) => plate.name)
    .filter((name) => name !== null);
  const short = textOf(alert, 'short_g') ?? numberOf(alert, 'short_g');

  return {
    rows: [
      ...(short === null ? [] : [{ name: 'Short by', value: `${Number(short)} g` }]),
      ...(plates.length ? [{ name: 'Doesn’t fit', value: plates.join(', ') }] : []),
    ],
    notes: alert.facts['waste_unknown'] ? ['Colour-change waste probably not included.'] : [],
  };
}
