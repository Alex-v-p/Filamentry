/**
 * Every link out of the Alerts pages, in one place (docs/design/flows/D7.md). A target that isn't
 * built yet is null: its button or link is then left out.
 */
import { filamentLinks } from '../../filament/data/filament-links';
import { plannerLinks } from '../../planner/data/planner-links';
import { printerLinks } from '../../printer/printer-links';

export const alertLinks = {
  inbox: '/alerts',

  /** The review of an alert with pictures; without pictures it opens the drawer. */
  review: (alertId: string): string => `/alerts/${alertId}`,

  settings: '/alerts/settings',

  /** Camera detection and the trial pages are built by later slices. */
  detection: null as string | null,

  trial: null as string | null,

  aiSettings: null as string | null,

  printer: printerLinks.printer,

  connection: printerLinks.connection,

  print: printerLinks.print,

  activityOf: (alertId: string): string => `/activity?item=${alertId}`,

  plan: plannerLinks.plan,

  fixes: plannerLinks.risk,

  weigh: filamentLinks.weigh,
};
