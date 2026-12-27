/** The filters of the Activity page: how they stand in the address and what the server is asked. */
import type { paths } from '../../../core/api/generated/api';
import { FilterCodec, choiceFilter, textFilter } from '../../../core/data/url-filters';
import {
  LocalDay,
  addDays,
  resolveLocalTime,
  toLocalDay,
} from '../../../shared/ui/forms/values/local-time';
import type { ActorType, Result, Topic } from './activity-types';

export const PERIODS = ['', 'today', '7d', '30d'] as const;

export type Period = (typeof PERIODS)[number];

/** In the order of the menus (board F11). */
export const ACTORS: readonly ActorType[] = ['owner', 'app', 'connector', 'ai'];

export const TOPICS: readonly Topic[] = [
  'models',
  'filament',
  'plans',
  'prints',
  'alerts',
  'settings',
];

export const RESULTS: readonly Result[] = [
  'succeeded',
  'failed',
  'cancelled',
  'proposed',
  'corrected',
  'undone',
  'rejected',
  'seen',
];

/** A shorter search is not sent (D9, "Search"). */
export const SEARCH_FROM = 2;

export interface ActivityView {
  q: string;

  when: Period;

  from: string;

  to: string;

  who: ActorType[];

  about: Topic[];

  result: Result[];

  /** The one thing whose history is shown. */
  item: string;
}

export type ActivityQuery = NonNullable<
  paths['/api/v1/activity/days']['get']['parameters']['query']
>;

const DAY = /^(\d{4})-(\d{2})-(\d{2})$/;

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Only known choices are read, so that a typed address can't make the server refuse the list. */
function choicesFilter<Choice extends string>(choices: readonly Choice[]): FilterCodec<Choice[]> {
  return {
    fallback: [],
    read: (values) => choices.filter((choice) => values.includes(choice)),
    write: (value) => value,
  };
}

/** Only days on the calendar, in years that a moment before or after still fits in. */
function isRealDay(text: string): boolean {
  const [, year, month, date] = (DAY.exec(text) ?? []).map(Number);

  return year >= 1900 && year < 9999 && toLocalDay(year, month, date) !== null;
}

function acceptedFilter(isAccepted: (text: string) => boolean): FilterCodec<string> {
  return {
    fallback: '',
    read: (values) => (isAccepted(values[0] ?? '') ? values[0] : ''),
    write: (value) => (value ? [value] : []),
  };
}

export const activityFilterSpec = {
  q: textFilter(),
  when: choiceFilter(PERIODS, ''),
  from: acceptedFilter(isRealDay),
  to: acceptedFilter(isRealDay),
  who: choicesFilter(ACTORS),
  about: choicesFilter(TOPICS),
  result: choicesFilter(RESULTS),
  item: acceptedFilter((text) => UUID.test(text)),
};

export function isFiltered(view: ActivityView): boolean {
  return (
    view.q.length >= SEARCH_FROM ||
    view.when !== '' ||
    view.from !== '' ||
    view.to !== '' ||
    view.who.length > 0 ||
    view.about.length > 0 ||
    view.result.length > 0 ||
    view.item !== ''
  );
}

/** The first and last chosen day; either can be missing in a typed address. */
export function dayLimits(
  view: ActivityView,
  today: LocalDay,
): { from: LocalDay | null; to: LocalDay | null } {
  switch (view.when) {
    case 'today':
      return { from: today, to: null };
    case '7d':
      return { from: addDays(today, -6), to: null };
    case '30d':
      return { from: addDays(today, -29), to: null };
    default:
      return { from: view.from || null, to: view.to || null };
  }
}

export function queryOf(view: ActivityView, today: LocalDay): ActivityQuery {
  const { from, to } = dayLimits(view, today);
  const query: ActivityQuery = {};

  if (view.q.length >= SEARCH_FROM) {
    query.q = view.q;
  }

  if (from) {
    query.since = startOfDay(from);
  }

  // `until` is not included, so it is the start of the next day.
  if (to) {
    query.until = startOfDay(addDays(to, 1));
  }

  if (view.who.length) {
    query.actor_type = view.who;
  }

  if (view.about.length) {
    query.topic = view.about;
  }

  if (view.result.length) {
    query.result = view.result;
  }

  if (view.item) {
    query.item_id = [view.item];
  }

  return query;
}

function startOfDay(day: LocalDay): string {
  const resolved = resolveLocalTime(day, '00:00');

  return resolved.exists ? resolved.instant : resolved.jumpInstant;
}
