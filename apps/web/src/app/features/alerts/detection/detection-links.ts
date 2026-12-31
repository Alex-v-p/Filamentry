/** The links out of Camera detection and out of a review's trial button. */
import { alertLinks } from '../data/alert-links';

export const detectionLinks = {
  inbox: alertLinks.inbox,

  page: '/alerts/detection',

  /** Where the row "Save pictures of my next print" stands (D7 "Save one print"). */
  saveRow: 'save-pictures',

  trial: '/alerts/detection/trial',

  review: alertLinks.review,

  print: alertLinks.print,

  connection: alertLinks.connection,

  get aiSettings(): string | null {
    return alertLinks.aiSettings;
  },

  storage: '/storage',
};
