/**
 * Every link out of the Alerts pages, in one place (docs/design/flows/D7.md). A target that isn't
 * built yet is null: its button or link is then left out.
 */
import { BUILT_PAGES } from '../../../core/shell/built-pages';
import { filamentLinks } from '../../filament/data/filament-links';
import { plannerLinks } from '../../planner/data/planner-links';
import { printerLinks } from '../../printer/printer-links';

export const alertLinks = {
  inbox: '/alerts',

  /** The review of an alert with pictures; without pictures it opens the drawer. */
  review: (alertId: string): string => `/alerts/${alertId}`,

  settings: '/alerts/settings',

  detection: '/alerts/detection',

  trial: '/alerts/detection/trial',

  get aiSettings(): string | null {
    return BUILT_PAGES.aiSettings ? '/settings/ai' : null;
  },

  printer: printerLinks.printer,

  connection: printerLinks.connection,

  print: printerLinks.print,

  activityOf: (alertId: string): string => `/activity?item=${alertId}`,

  plan: plannerLinks.plan,

  fixes: plannerLinks.risk,

  weigh: filamentLinks.weigh,
};
