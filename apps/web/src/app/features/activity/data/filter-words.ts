/**
 * The words of the filters: the chips, the line above the results and the title when nothing is
 * found (docs/design/D9.md, "Line above the results" and "No results").
 */
import { dayRangeText } from '../../../shared/ui/forms/values/date-text';
import type { LocalDay } from '../../../shared/ui/forms/values/local-time';
import { groupThousands } from '../../../shared/ui/numbers/amounts';
import { ActivityView, SEARCH_FROM } from './activity-address';
import type { ActorType, Result, Topic } from './activity-types';

export const ACTOR_NAMES: Record<ActorType, string> = {
  owner: 'You',
  app: 'Filamentry',
  connector: 'Printer',
  ai: 'AI',
};

export const TOPIC_NAMES: Record<Topic, string> = {
  models: 'Models',
  filament: 'Filament',
  plans: 'Plans',
  prints: 'Prints',
  alerts: 'Alerts',
  settings: 'Settings and sign-in',
};

export const RESULT_NAMES: Record<Result, string> = {
  succeeded: 'Saved',
  failed: 'Failed',
  cancelled: 'Cancelled',
  proposed: 'Waiting for you',
  corrected: 'Corrected later',
  undone: 'Undone',
  rejected: 'Rejected by you',
  seen: 'Seen',
};

export const PERIOD_NAMES = {
  '': 'Any time',
  today: 'Today',
  '7d': 'Last 7 days',
  '30d': 'Last 30 days',
};

/** Who, inside a sentence: "by you", "by the printer". */
const ACTOR_IN_SENTENCE: Record<ActorType, string> = {
  owner: 'you',
  app: 'Filamentry',
  connector: 'the printer',
  ai: 'AI',
};

/** "failed", "failed or cancelled", "failed, cancelled or undone" */
export function anyOf(words: readonly string[]): string {
  if (words.length < 2) {
    return words.join('');
  }

  return `${words.slice(0, -1).join(', ')} or ${words.at(-1)}`;
}

/** What a chip names: up to 2 choices, then "3 chosen". */
export function chipValues(names: readonly string[]): string[] {
  return names.length > 2 ? [`${names.length} chosen`] : [...names];
}

export function entriesWord(count: number): string {
  return `${groupThousands(String(count))} ${count === 1 ? 'entry' : 'entries'}`;
}

/** "9 to 15 Jan" for chosen dates; empty without them. */
export function chosenDates(view: ActivityView, today: LocalDay): string {
  const from = view.from || view.to;
  const to = view.to || view.from;

  return from ? dayRangeText({ from, to }, today) : '';
}

function dateWords(view: ActivityView, today: LocalDay): string {
  switch (view.when) {
    case 'today':
      return 'today';
    case '7d':
      return 'in the last 7 days';
    case '30d':
      return 'in the last 30 days';
  }

  const { from, to } = view;

  if (from && to) {
    const range = chosenDates(view, today);

    return from === to ? `on ${range}` : `from ${range}`;
  }

  if (from) {
    return `since ${chosenDates(view, today)}`;
  }

  return to ? `up to ${chosenDates(view, today)}` : '';
}

/**
 * Everything after the count, in the order of D9: search, result, who, about, date.
 * `itemName` is the thing whose history is shown, when it is known.
 */
export function filterTail(view: ActivityView, itemName: string, today: LocalDay): string {
  const item = view.item && itemName ? ` about ${itemName}` : '';
  const search = view.q.length >= SEARCH_FROM ? ` with “${view.q}”` : '';
  const parts = [
    anyOf(view.result.map((result) => lowerFirst(RESULT_NAMES[result]))),
    view.who.length ? `by ${anyOf(view.who.map((actor) => ACTOR_IN_SENTENCE[actor]))}` : '',
    view.about.length
      ? `about ${anyOf(view.about.map((topic) => lowerFirst(TOPIC_NAMES[topic])))}`
      : '',
    dateWords(view, today),
  ];
  const listed = parts.filter(Boolean).map((part) => `, ${part}`);

  return `${item}${search}${listed.join('')}`;
}

function lowerFirst(word: string): string {
  return word.charAt(0).toLowerCase() + word.slice(1);
}
