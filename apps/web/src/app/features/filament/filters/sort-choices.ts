/** The orders of the list (H15.2). */
import { MenuEntry, Surfaces, openMenu } from '../../../shared/ui/surface';
import type { Sort } from '../data/list-address';

export const SORT_WORDS: Record<Sort, string> = {
  plan: 'In your plan first',
  name: 'Name',
  free: 'Most free to use',
  least: 'Least on the spool',
  weighed: 'Weighed longest ago',
  added: 'Last added',
};

export function openSortMenu(
  surfaces: Surfaces,
  origin: HTMLElement,
  current: Sort,
  choose: (sort: Sort) => void,
): void {
  const entries: MenuEntry[] = Object.entries(SORT_WORDS).map(([sort, text]) => ({
    text,
    chosen: sort === current,
    run: () => choose(sort as Sort),
  }));

  openMenu(surfaces, { title: 'Sort spools', heading: 'Sort by', origin, entries });
}
