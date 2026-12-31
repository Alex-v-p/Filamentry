/** Which spools can get a label, in the order of the list, and what each label says. */
import { Observable, forkJoin, map, of, switchMap } from 'rxjs';

import type { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { formatGramsAmount } from '../../../shared/ui/numbers/amounts';
import { kindText } from '../list/row-words';

type SpoolView = components['schemas']['SpoolView'];

export interface SpoolLabel {
  id: string;

  code: string;

  name: string;

  material: string;

  /** "Black PETG". */
  filament: string;

  /** "empty 200 g", "empty ≈199 g" or "empty weight unknown". */
  empty: string;

  wasPrinted: boolean;

  isSample: boolean;

  isUsedUp: boolean;
}

const MOST_AT_ONCE = 200;

export function emptyWeightText(tare: string | null, isGuess: boolean): string {
  if (tare === null) {
    return 'empty weight unknown';
  }

  const grams = formatGramsAmount(tare, 'used')!;

  return isGuess ? `empty ≈${grams}` : `empty ${grams}`;
}

function toLabel(spool: SpoolView): SpoolLabel {
  const colour = spool.colour_name;
  const material = spool.material ?? 'Material unknown';

  return {
    id: spool.id,
    code: spool.code ?? '',
    name: spool.label,
    material,
    filament: colour ? `${colour} ${material}` : material,
    empty: emptyWeightText(spool.tare_g, spool.tare_is_guess),
    wasPrinted: spool.label_printed_at !== null,
    isSample: spool.simulated,
    isUsedUp: spool.retired_at !== null,
  };
}

/** "PETG, empty 200 g", the second line in the list of spools. */
export function listLine(label: SpoolLabel): string {
  return `${label.material}, ${label.empty}`;
}

/** Every spool, also the used up ones: the one the page was opened from can be one. */
function allSpools(api: ApiClient, offset = 0): Observable<SpoolView[]> {
  return api
    .get('/api/v1/spools', { query: { include_retired: true, limit: MOST_AT_ONCE, offset } })
    .pipe(
      switchMap((page) => {
        const next = offset + page.items.length;

        if (next >= page.total || !page.items.length) {
          return of(page.items);
        }

        return allSpools(api, next).pipe(map((rest) => [...page.items, ...rest]));
      }),
    );
}

/**
 * The spools in use in the default order of the list, then the used up spools that `asked` for by
 * the address.
 */
export function loadLabels(api: ApiClient, asked: readonly string[]): Observable<SpoolLabel[]> {
  return forkJoin({ list: api.get('/api/v1/filament'), spools: allSpools(api) }).pipe(
    map(({ list, spools }) => {
      const byId = new Map(spools.map((spool) => [spool.id, spool]));
      const inUse = list.items.map((row) => row.spool.id);
      const usedUp = asked.filter((id) => byId.get(id)?.retired_at);

      return [...inUse, ...usedUp].flatMap((id) => {
        const spool = byId.get(id);

        return spool ? [toLabel(spool)] : [];
      });
    }),
  );
}

/**
 * The spools that were asked for; else every spool whose label was never printed, leaving the
 * samples out once there is one of the owner's own.
 */
export function chosenAtFirst(
  labels: readonly SpoolLabel[],
  asked: readonly string[],
): Set<string> {
  if (asked.length) {
    return new Set(labels.filter((label) => asked.includes(label.id)).map((label) => label.id));
  }

  const hasOwn = labels.some((label) => !label.isSample);

  return new Set(
    labels
      .filter((label) => !label.wasPrinted && !(hasOwn && label.isSample))
      .map((label) => label.id),
  );
}
