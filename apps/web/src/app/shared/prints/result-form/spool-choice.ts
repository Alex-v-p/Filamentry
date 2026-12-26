/**
 * The spool list of a line (J15.6): the spools of the print's kind, "I don't know which spool" at
 * the end, and a spool that is on a line already unavailable.
 *
 * Built here on the shared pick list: D4's spool field has neither of the last two yet.
 */
import { Signal, computed } from '@angular/core';

import { formatGramsAmount } from '../../ui/numbers/amounts';
import { PickListState, PickOption, SurfaceOpener, openPickList } from '../../ui/surface';
import {
  OfferedSpools,
  SpoolRow,
  offeredRows,
} from '../../../features/filament/picker/spool-options';
import { onSpoolText } from '../../../features/filament/text/amount-text';
import type { SpoolRef } from './api-types';

const UNKNOWN = 'unknown';

export interface SpoolChoiceOptions {
  origin: HTMLElement;

  /** Undefined while loading. */
  rows: Signal<readonly SpoolRow[] | undefined>;

  failed: Signal<boolean>;

  retry: () => void;

  isDemoPrint: boolean;

  /** Spools that are on a line of this print. */
  taken: readonly string[];

  chosen: string | null;
}

/** Undefined: nothing was picked. Null: "I don't know which spool". */
export async function chooseSpool(
  surfaces: SurfaceOpener,
  options: SpoolChoiceOptions,
): Promise<SpoolRef | null | undefined> {
  const state = computed<PickListState<string>>(() => listState(options));
  const result = await openPickList(surfaces, {
    title: 'Choose a spool',
    origin: options.origin,
    state,
    chosen: options.chosen ?? undefined,
    searchable: true,
    retry: options.retry,
  }).closed;

  if (!result || !('picked' in result)) {
    return undefined;
  }

  if (result.picked === UNKNOWN) {
    return null;
  }

  const row = options.rows()?.find((one) => one.spool.id === result.picked);

  return row && refOf(row);
}

function listState(options: SpoolChoiceOptions): PickListState<string> {
  const rows = options.rows();

  if (!rows) {
    return options.failed()
      ? { status: 'failed', text: 'The spools didn’t load' }
      : { status: 'loading' };
  }

  const offers: OfferedSpools = options.isDemoPrint ? 'demo' : 'own';
  const hasOwn = rows.some((row) => !row.spool.is_demo);
  const spools: PickOption<string>[] = offeredRows(rows, offers).map((row) => ({
    value: row.spool.id,
    text: `${row.spool.label} ${row.spool.code ?? ''}`.trim(),
    detail: detailOf(row),
    unavailable:
      options.taken.includes(row.spool.id) && row.spool.id !== options.chosen
        ? 'Already on this print.'
        : undefined,
    picture: { kind: 'dot', colour: row.spool.colour_hex },
  }));
  const unknown: PickOption<string> = {
    value: UNKNOWN,
    text: 'I don’t know which spool',
    picture: { kind: 'icon', name: 'q' },
    group:
      options.isDemoPrint && hasOwn
        ? 'This is a demo print, so only sample spools are listed.'
        : undefined,
  };

  return { status: 'ready', options: [...spools, unknown] };
}

function detailOf(row: SpoolRow): string {
  const left = formatGramsAmount(row.amount.net_g) ? `, ${onSpoolText(row.amount)} left` : '';

  return `${row.spool.material}${left}`;
}

function refOf({ spool }: SpoolRow): SpoolRef {
  return {
    spool_id: spool.id,
    label: spool.label,
    code: spool.code,
    material: spool.material,
    colour_name: spool.colour_name,
    colour_hex: spool.colour_hex,
  };
}
