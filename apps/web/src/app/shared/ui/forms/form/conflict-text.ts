import { formatTime, localDay } from '../../../../core/format/instant';
import { dayText } from '../values/date-text';
import { LocalDay } from '../values/local-time';
import { FieldConflict, capitalised, joinNouns } from './merge';

/** " at 18:14", on another day " on Wed 14 Jan"; empty when it isn't known. */
export function changedAtText(changedAt: string | null, today: LocalDay): string {
  const day = localDay(changedAt);

  if (day === null) {
    return '';
  }

  return day === today ? ` at ${formatTime(changedAt)}` : ` on ${dayText(day, today)}`;
}

/** "The name was changed", "The name and the weight were changed" */
export function changedText(conflicts: readonly FieldConflict<never>[]): string {
  const nouns = capitalised(joinNouns(conflicts.map(({ noun }) => noun)));

  return `${nouns} ${isPlural(conflicts) ? 'were' : 'was'} changed`;
}

/** "The name you don’t choose stays in Activity." */
export function notChosenText(conflicts: readonly FieldConflict<never>[]): string {
  return conflicts.length === 1 && !conflicts[0].plural
    ? `${capitalised(conflicts[0].noun)} you don’t choose stays in Activity.`
    : 'The values you don’t choose stay in Activity.';
}

function isPlural(conflicts: readonly FieldConflict<never>[]): boolean {
  return conflicts.length > 1 || conflicts[0].plural;
}
