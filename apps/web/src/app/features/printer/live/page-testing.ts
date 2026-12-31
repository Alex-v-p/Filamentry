/** An answer of `GET /printer/page` with nothing in it, for specs to change. */
import type { PrinterPageData } from './page-types';

export const PAGE: PrinterPageData = {
  earlier: [],
  error_code: null,
  headline: null,
  last_end: null,
  last_known: null,
  needs_you: 0,
  next_in_plan: null,
  needs_you_print: null,
  needs_you_spools: [],
  printer: null,
  progress_pct: null,
  state: 'idle',
  watching_paused_until: null,
};
