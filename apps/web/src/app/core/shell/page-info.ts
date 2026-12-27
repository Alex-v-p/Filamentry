/** What a route tells the shell about its page. Set as `data: { page }` on the route. */
import type { IconName } from '../../shared/ui/icon/icons';

export type Destination = 'library' | 'filament' | 'planner' | 'printer' | 'more';

export interface PageAction {
  icon: IconName;

  label: string;

  link?: string;

  run?: (origin: HTMLElement) => void;

  /** Saves, or only opens a form: unavailable without a connection. */
  needsConnection?: boolean;
}

export interface PageInfo {
  /** In the phone's top bar and, with ", Filamentry", in the browser tab. */
  title: string;

  /** The page shows that title itself, so the phone's bar leaves it out. */
  hideBarTitle?: boolean;

  /** Main pages have a large title and the bell; pages inside have the back arrow. */
  kind: 'main' | 'inside';

  destination?: Destination;

  /** Where the back arrow of a page inside goes when it was opened directly. */
  up?: string;

  /**
   * Other pages above this one: the arrow goes back to the one you came from. `any` is for a page
   * that is opened from anywhere, such as Alerts.
   */
  alsoUp?: readonly string[] | 'any';

  actions?: readonly PageAction[];

  /** A search icon on the phone; the library has a field of its own instead. */
  search?: boolean;

  bell?: boolean;
}

/** A line under the header that belongs to the page, such as "This model is archived". */
export interface PageLine {
  icon: IconName;

  lead: string;

  text: string;

  action?: { label: string; run: () => void; needsConnection?: boolean };
}

/** What an open page knows better than its route, such as the name of a spool. */
export interface PageOverride extends Partial<PageInfo> {
  /** The phone title in the smaller size, for long names on a main page. */
  smallTitle?: boolean;

  line?: PageLine;

  /** The page says what is wrong with the disk itself, so the bar offers no way there. */
  tellsAboutDisk?: boolean;
}
