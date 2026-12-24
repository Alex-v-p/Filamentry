/** The words on the filter button, its chips and the popover's counts (H13, H15.1). */
import { ListView, isNarrowed } from '../data/list-address';
import { filterSummary } from '../../../shared/ui/lists';

export interface AppliedFilter {
  label: string;

  /** The view without this filter. */
  without: ListView;
}

export function appliedFilters(view: ListView): AppliedFilter[] {
  const applied: AppliedFilter[] = [];

  if (view.material.length) {
    applied.push({
      label: filterSummary('Material', view.material),
      without: { ...view, material: [] },
    });
  }

  if (view.colour.length) {
    applied.push({ label: filterSummary('Colour', view.colour), without: { ...view, colour: [] } });
  }

  if (view.free !== null) {
    applied.push({ label: `At least ${view.free} g free`, without: { ...view, free: null } });
  }

  if (view.needs) {
    applied.push({ label: 'Needs weighing', without: { ...view, needs: false } });
  }

  if (view.loaded) {
    applied.push({ label: 'Loaded in the printer', without: { ...view, loaded: false } });
  }

  return applied;
}

/** "Filter (2)". */
export function filterButtonText(view: ListView): string {
  const count = appliedFilters(view).length;

  return count ? `Filter (${count})` : 'Filter';
}

/** The button of the popover, from the draft's answer; null while nothing is known. */
export function showText(
  view: ListView,
  answer: { matching: number; matching_samples: number } | undefined,
): string {
  if (!answer) {
    return 'Show spools';
  }

  // Only sample spools match: say so rather than "Show 0 spools".
  if (isNarrowed(view) && answer.matching === 0 && answer.matching_samples > 0) {
    return `Show ${spoolCount(answer.matching_samples, 'sample spool')}`;
  }

  return `Show ${spoolCount(answer.matching)}`;
}

export function spoolCount(count: number, noun = 'spool'): string {
  return `${count} ${noun}${count === 1 ? '' : 's'}`;
}

/** Under a tick box of the popover. */
export function tickText(count: number): string {
  return count === 0 ? 'None with these choices' : spoolCount(count);
}
