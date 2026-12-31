/** The details of one spool in words (H1, H36). */
import type { components } from '../../../core/api/generated/api';
import { printCostText } from '../../../shared/prints/print-cost';
import type { SpoolPageData } from '../forms/plan-words';
import { exactGrams } from '../text/amount-text';

type SpoolView = components['schemas']['SpoolView'];

export function emptySpoolText(spool: SpoolView): string {
  if (spool.saved_tare_g === null) {
    return 'Unknown';
  }

  const grams = exactGrams(spool.saved_tare_g);

  if (!spool.tare_is_guess) {
    return `${grams}, entered by you`;
  }

  return spool.tare_copied_from ? `≈${grams}, copied from ${spool.tare_copied_from}` : `≈${grams}`;
}

/** "€ 21.99 for 1,000 g" */
export function priceText(spool: SpoolView): string {
  if (spool.price === null) {
    return 'Not entered';
  }

  const full = spool.bought_net_g === null ? '' : ` for ${exactGrams(spool.bought_net_g)}`;

  return `€ ${spool.price}${full}`;
}

/** "Split Ethernet sleeve cost about € 0.28." Without a price there is no cost line. */
export function costText(lastPrint: SpoolPageData['last_print']): string | null {
  if (!lastPrint || lastPrint.cost === null) {
    return null;
  }

  const cost = printCostText(lastPrint.cost_exact, lastPrint.is_minimum);

  return cost === 'Unknown' ? null : `${lastPrint.label ?? 'A print'} cost ${cost}.`;
}
