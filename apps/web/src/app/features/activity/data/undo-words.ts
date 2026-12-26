/** The words of the undo window (docs/design/D9.md, "Undo", boards F12). */
import type { ApiProblem } from '../../../core/api/problem';
import { formatDate, formatTime } from '../../../core/format/instant';
import { WEEKDAYS } from '../../../shared/ui/forms/values/date-text';
import type { Entry, UndoPreview } from './activity-types';
import { FIELD_NAMES } from './entry-words';
import { itemPage } from './item-pages';
import { spoolAmounts, spoolName } from './preview-rows';

export interface WindowWords {
  title: string;

  keep: string;

  confirm: string;

  note: string;
}

const BOTH_STAY = 'Both entries stay in the history. The undo is added as a new one.';

const WEEKDAY_NAMES: Record<string, string> = {
  Mon: 'Monday',
  Tue: 'Tuesday',
  Wed: 'Wednesday',
  Thu: 'Thursday',
  Fri: 'Friday',
  Sat: 'Saturday',
  Sun: 'Sunday',
};

export function windowWords(entry: Entry, preview: UndoPreview | null): WindowWords {
  const amounts = preview ? spoolAmounts(entry, preview) : [];
  const single = amounts.length === 1 ? amounts[0] : null;
  const keep = single && single.now !== 'Unknown' ? `Keep ${single.now}` : 'Keep it';

  if (entry.action === 'spool.tare_corrected') {
    return { title: 'Undo the corrected weight?', keep, confirm: 'Undo the correction', note: BOTH_STAY };
  }

  if (entry.action === 'spool.weighed') {
    const isFirst = single?.after === 'Unknown';
    const item = entry.items.find((one) => one.kind === 'spool');

    return {
      title: isFirst
        ? `Undo the first weighing of ${spoolName(entry)}?`
        : `Undo the weighing of ${item?.name ?? ''}?`,
      keep,
      confirm: 'Undo',
      note: isFirst
        ? 'Unknown is never counted as 0. New plans can’t use it until you weigh it again.'
        : BOTH_STAY,
    };
  }

  return { title: 'Undo this change?', keep, confirm: 'Undo', note: BOTH_STAY };
}

/** "White is back to 566 g", else "Undone". */
export function undoneText(entry: Entry, preview: UndoPreview | null): string {
  const amounts = preview ? spoolAmounts(entry, preview) : [];
  const item = entry.items.find((one) => one.kind === 'spool');

  if (amounts.length === 1 && amounts[0].after !== 'Unknown' && item?.name) {
    return `${item.name} is back to ${amounts[0].after}`;
  }

  return 'Undone';
}

/** "White still has 584 g.", under "It wasn’t undone". */
export function stillText(entry: Entry, preview: UndoPreview | null): string {
  const amounts = preview ? spoolAmounts(entry, preview) : [];
  const item = entry.items.find((one) => one.kind === 'spool');

  if (amounts.length === 1 && amounts[0].now !== 'Unknown' && item?.name) {
    return `${item.name} still has ${amounts[0].now}.`;
  }

  return '';
}

export interface Refusal {
  title: string;

  text: string;

  /** The entry in the way, when its own sentence says what happened. */
  newerEventId: string | null;

  open: { words: string; page: string } | null;
}

/** Why the server says no, with D9's words where it has them for the reason. */
export function refusalOf(entry: Entry, problem: ApiProblem): Refusal {
  const { reason, by_event_id, by_occurred_at, newer_changes, day, date } = problem.context as {
    reason?: string;
    by_event_id?: string | null;
    by_occurred_at?: string | null;
    newer_changes?: Record<string, { to?: unknown }>;
    day?: number;
    date?: string;
  };
  const refusal: Refusal = {
    title: 'This can’t be undone any more',
    text: problem.detail,
    newerEventId: null,
    open: openOf(entry),
  };

  if (reason === 'newer_weighing') {
    const item = entry.items.find((one) => one.kind === 'spool');

    return {
      ...refusal,
      title: `${item?.name ?? 'The spool'} was weighed again`,
      text: 'Undoing the old correction has no effect on it.',
      newerEventId: by_event_id ?? null,
    };
  }

  const obstacle = obstacleText(reason, day, date);

  if (obstacle) {
    return { ...refusal, text: obstacle };
  }

  const [field, change] = Object.entries(newer_changes ?? {})[0] ?? [];

  if (field && FIELD_NAMES[field] && typeof change.to === 'string' && by_occurred_at) {
    const name = FIELD_NAMES[field].toLowerCase();
    const when = `${formatDate(by_occurred_at)}, ${formatTime(by_occurred_at)}`;

    return {
      ...refusal,
      text: `You changed this ${name} again on ${when}, to “${change.to}”. Undoing the older change would lose that.`,
    };
  }

  return refusal;
}

/** D9, "Hours that can't come back". */
function obstacleText(reason: string | undefined, day?: number, date?: string): string | null {
  switch (reason) {
    case 'no_swap_time_left':
      return 'Can’t be undone: no time in the week would be left for a swap.';
    case 'in_sleep_hours':
      return 'Can’t be undone: these hours are in your sleep hours now.';
    case 'swap_hours_in_sleep':
      return `Can’t be undone: your swap hours on ${WEEKDAY_NAMES[WEEKDAYS[day ?? 0]]} would be in these sleep hours.`;
    case 'overlaps_other_hours':
      return 'Can’t be undone: these hours overlap others you set since.';
    case 'overlaps_day_at_home': {
      // "24 Jan": the date without its year.
      const atHome = date ? formatDate(`${date}T12:00:00Z`)?.slice(0, -5) : null;

      return `Can’t be undone: these hours overlap a day at home, ${atHome ?? 'since'}.`;
    }
    default:
      return null;
  }
}

function openOf(entry: Entry): Refusal['open'] {
  if (entry.topic === 'settings') {
    return { words: 'Open settings', page: '/settings' };
  }

  for (const item of entry.items) {
    const page = item.is_gone ? null : itemPage(item.kind, item.id);

    if (page && item.kind === 'spool') {
      return { words: 'See the spool', page };
    }

    if (page && item.kind === 'model') {
      return { words: 'Open the model', page };
    }
  }

  return null;
}
