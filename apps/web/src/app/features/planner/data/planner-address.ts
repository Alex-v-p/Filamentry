/**
 * The query strings of the planner's pages (docs/design/D5.md). Pages read and write them with
 * `UrlFilters`; `risk?plate=`, `fit?plate=` and `edit?project=` are plain values.
 */
import { choiceFilter, textFilter } from '../../../core/data/url-filters';

/** `/planner` and `/planner/plates?q=&filter=&sort=`. The server's plan names the choices. */
export const plateListAddress = {
  q: textFilter(),
  filter: textFilter(),
  sort: textFilter(),
};

/** `/planner/start-now?back=22:00`. Empty means today's end of swap hours. */
export const startNowAddress = {
  back: textFilter(),
};

/** `/projects?show=&sort=` */
export const projectsAddress = {
  show: choiceFilter(['open', 'needs-you', 'finished'], 'open'),
  sort: textFilter(),
};
