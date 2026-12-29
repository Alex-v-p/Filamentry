/** The words of the undo window (docs/design/D9.md, "Undo", boards F12). */
import type { ApiProblem } from '../../../core/api/problem';
import {
  calendarDate,
  formatTime,
  joinDayAndTime,
  localDay,
} from '../../../core/format/instant';
import { WEEKDAYS } from '../../../shared/ui/forms/values/date-text';
import { LocalDay, addDays } from '../../../shared/ui/forms/values/local-time';
import { plannerLinks } from '../../planner/data/planner-links';
import { printerLinks } from '../../printer/printer-links';
import type { Entry, UndoPreview } from './activity-types';
import { FIELD_NAMES, dayAndMonth } from './entry-words';
import { itemPage } from './item-pages';
import { spoolAmounts, spoolName, valueText } from './preview-rows';
import { InTheWay, NO_REASON, ReasonText, knownReason } from './undo-reasons';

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
    return {
      title: 'Undo the corrected weight?',
      keep,
      confirm: 'Undo the correction',
      note: BOTH_STAY,
    };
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

  if (isAboutAPlan(entry)) {
    return { title: 'Undo this change?', keep: 'Keep the plan', confirm: 'Undo', note: BOTH_STAY };
  }

  return { title: 'Undo this change?', keep, confirm: 'Undo', note: BOTH_STAY };
}

function isAboutAPlan(entry: Entry): boolean {
  return entry.action.startsWith('plan.');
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

  reason: ReasonText;

  /** How it is now, such as "It stays muted until tomorrow 07:00." */
  now: string | null;

  /** The entry in the way, when its own sentence says what happened. */
  newerEventId: string | null;

  open: { words: string; page: string } | null;
}

/** The kind of alert after the refusal, as `alerts/mutes.py` gives it. */
interface KindNow {
  muted: boolean;

  muted_until: string | null;

  until_attempt_id: string | null;

  /** The time by which `muted_until` counts: that of the recording for the demo. */
  now: string;
}

interface RefusalFacts extends InTheWay {
  kind_now?: KindNow;

  /** The newer values in words, from a module whose fields have no name here. */
  newer_detail?: string;

  day?: number;

  date?: string;
}

/** What the undone entry was, when a newer weighing counts. */
const OLDER_WEIGHTS: Record<string, string> = {
  'spool.weighed': 'old weighing',
  'spool.tare_corrected': 'old correction',
};

const ABOUT_A_MUTE = new Set([
  'mute_ended',
  'mute_end_passed',
  'print_already_ended',
  'print_not_running',
]);

/** Why the server says no, with D9's words where it has them for the reason. */
export function refusalOf(entry: Entry, problem: ApiProblem, today: LocalDay): Refusal {
  const facts = problem.context as RefusalFacts;
  const { reason, by_event_id, by_occurred_at, newer_changes, newer_detail, day, date } = facts;
  // Any other answer, such as "This was already undone.", has its own sentence.
  // The planner writes its own reason, such as "A print of this plan has started."
  const hasOwnReason = problem.code !== 'cannot_be_undone' || isAboutAPlan(entry);
  const otherwise = hasOwnReason ? problem.detail : NO_REASON;
  const refusal: Refusal = {
    title: 'This can’t be undone any more',
    reason: knownReason(entry, facts, today) ?? asReason(otherwise),
    now: null,
    newerEventId: null,
    open: openOf(entry),
  };

  if (reason && ABOUT_A_MUTE.has(reason)) {
    return {
      ...refusal,
      now: facts.kind_now ? kindNowText(facts.kind_now) : null,
      // The page where a kind is muted, never the settings page that only summarises it.
      open: { words: 'Which alerts you get', page: `${printerLinks.alerts}/settings` },
    };
  }

  if (reason === 'newer_weighing') {
    const item = entry.items.find((one) => one.kind === 'spool');

    return {
      ...refusal,
      title: `${item?.name ?? 'The spool'} was weighed again`,
      reason: asReason(
        `Undoing the ${OLDER_WEIGHTS[entry.action] ?? 'older change'} has no effect on it.`,
      ),
      newerEventId: by_event_id ?? null,
    };
  }

  const obstacle = obstacleText(reason, today, day, date);

  if (obstacle) {
    return { ...refusal, reason: asReason(obstacle) };
  }

  if (reason !== 'changed_since') {
    return refusal;
  }

  const when = joinDayAndTime(
    calendarDate(by_occurred_at, Date.parse(`${today}T12:00:00Z`)),
    formatTime(by_occurred_at),
  );

  if (entry.topic === 'settings') {
    const changed = when ? `You changed this again on ${when}.` : 'This was changed since.';
    const sentences = [changed, newer_detail, 'Change it in Settings instead.'];

    return { ...refusal, reason: asReason(sentences.filter(Boolean).join(' ')) };
  }

  const [field, change] = Object.entries(newer_changes ?? {})[0] ?? [];
  const name = FIELD_NAMES[field ?? '']?.toLowerCase();
  const newValue = change ? newValueText(change as NewerChange) : null;

  if (name && newValue && when) {
    return {
      ...refusal,
      reason: asReason(
        `You changed this ${name} again on ${when}, to ${newValue}. Undoing the older change would lose that.`,
      ),
    };
  }

  return refusal;
}

interface NewerChange {
  to: unknown;

  unit?: string;
}

/** What the owner typed stands in quotes. Null for a value that means nothing to the owner. */
function newValueText({ to, unit }: NewerChange): string | null {
  const text = valueText(to, unit);

  return text && typeof to === 'string' && to && !unit ? `“${text}”` : text;
}

function asReason(text: string): ReasonText {
  return { before: text, link: null, after: '' };
}

/** "It stays muted until tomorrow 07:00." */
export function kindNowText(kind: KindNow): string {
  if (!kind.muted) {
    return 'You can mute it again under Which alerts you get.';
  }

  if (kind.until_attempt_id) {
    return 'It stays muted until this print ends.';
  }

  const day = localDay(kind.muted_until);
  const today = localDay(kind.now);

  if (!day || !today) {
    return 'It stays muted.';
  }

  const time = formatTime(kind.muted_until);

  if (day === today) {
    return `It stays muted until ${time}.`;
  }

  return day === addDays(today, 1)
    ? `It stays muted until tomorrow ${time}.`
    : `It stays muted until ${dayAndMonth(day, today)}, ${time}.`;
}

/** D9, "Hours that can't come back". */
function obstacleText(
  reason: string | null | undefined,
  today: LocalDay,
  day?: number,
  date?: string,
): string | null {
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
      const atHome = date
        ? calendarDate(`${date}T12:00:00Z`, Date.parse(`${today}T12:00:00Z`), { weekday: false })
        : null;

      return `Can’t be undone: these hours overlap a day at home, ${atHome ?? 'since'}.`;
    }
    default:
      return null;
  }
}

function openOf(entry: Entry): Refusal['open'] {
  if (isAboutAPlan(entry)) {
    return { words: 'Open plan', page: plannerLinks.plan };
  }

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
