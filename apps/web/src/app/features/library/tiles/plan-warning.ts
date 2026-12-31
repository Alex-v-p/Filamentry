/**
 * The planner's warning on a model that only fits because its planned plates keep their spools,
 * while a print outside the plan uses them (D1, "Filament of a running or unconfirmed print").
 */
import type { FactsState } from '../data/library-facts';
import type { ModelFacts } from '../data/library-types';
import { andList } from '../filters/filter-words';

type UsedByPrint = NonNullable<ModelFacts['plan']['value']>['spools_in_use'][number];

function sentence({ print, spools, is_confirmed }: UsedByPrint): string {
  const labels = andList(spools.map((spool) => spool.label));
  const them = spools.length === 1 ? 'it' : 'them';
  const name = print.name ?? 'a print';
  const first = name.charAt(0).toUpperCase() + name.slice(1);

  if (is_confirmed) {
    return `How much ${name} used of ${labels} is unknown. Weigh ${them}.`;
  }

  switch (print.end) {
    case 'ended':
      return `${first} used ${labels}. Weigh ${them}, or confirm the print with its grams.`;
    case 'not_known':
      return `${first} may still be using ${labels}. Weigh ${them} after it.`;
    default:
      return `${first} is using ${labels}. Weigh ${them} after it.`;
  }
}

export function planWarnings(facts: FactsState): string[] {
  const plan = facts.state === 'ready' ? facts.facts.plan.value : null;

  return plan?.spools_in_use?.map(sentence) ?? [];
}
