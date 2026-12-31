/** The figures under "Filament left". */
import { onSpoolText, roundedGrams } from '../text/amount-text';
import { freeText } from '../text/free-text';
import type { PrintInQuestion } from './weigh-types';
import type { Fact, Result, WeighState } from './weigh-view-types';
import { differenceText, grams, holdOfPrint, notMeasuredText, reservedRow } from './weigh-words';

export function resultOf(state: WeighState): Result {
  const preview = state.preview!;
  const after = preview.after!;
  const left = onSpoolText(after);
  const difference = differenceText(preview.delta_g);
  const isKnownBefore = preview.before.net_g !== null;
  const facts: Fact[] = [];
  let detail: string | null = null;

  if (state.measured) {
    detail = difference === null ? null : `Measured now, ${difference}`;
  } else if (state.running) {
    pushRunningFacts(facts, state, state.running);
  } else {
    facts.push({ label: 'Before', value: onSpoolText(preview.before) });

    if (isKnownBefore && difference !== null) {
      facts.push({ label: 'Difference', value: difference.replace(' than before', '') });
    }

    const reserved = reservedRow(after, preview.holds);

    if (reserved) {
      facts.push({ label: 'Reserved', value: reserved });
    }

    facts.push({ label: 'Free to use', value: freeText(after).text });
  }

  return {
    left,
    detail,
    facts,
    note: planNote(state),
    measures: measureLines(state),
  };
}

function pushRunningFacts(facts: Fact[], state: WeighState, running: PrintInQuestion): void {
  const preview = state.preview!;
  const after = preview.after!;
  const reserved = reservedRow(after, preview.holds);
  const held = holdOfPrint(preview.holds, running.attempt_id)?.grams ?? null;

  if (!reserved) {
    return;
  }

  const ofThisPrint = held ? `, ${roundedGrams(held, 'reserved')} of it for this print` : '';

  facts.push({
    label: 'Reserved',
    value: `${roundedGrams(after.reserved_g, 'reserved')}${ofThisPrint}`,
  });
  facts.push({ label: 'Free to use', value: freeText(after).text });
}

/** Whether the plan still works with this weight. Never said while a print runs. */
function planNote({ preview, running, printId }: WeighState): Result['note'] {
  const after = preview!.after!;
  const hasPlan = after.reserved_g !== '0' && Number(after.reserved_g) > 0;
  const isShort = Number(after.short_g ?? 0) > 0;

  // The server says whether the accepted plan still fits; null or false is never called "works".
  const stillFits = preview!.plan?.still_fits === true;

  if (running || printId || !hasPlan || isShort || after.free_g === null || !stillFits) {
    return null;
  }

  if (after.reserved_misses_waste) {
    return {
      text: 'Still fits, without colour-change waste. Weigh it after the print.',
      isGood: false,
    };
  }

  return { text: 'Your plan still works with this weight.', isGood: true };
}

/** What the weighing says about the print of the form that opened the panel (H5.12, H5.13). */
function measureLines({ preview, printId }: WeighState): string[] {
  const measures = preview?.measures;

  if (!printId || !preview || !measures) {
    return [];
  }

  const print = holdOfPrint(preview.holds, printId)?.label ?? 'this print';

  if (measures.used_g !== null) {
    const used = grams(measures.used_g);

    return [
      `This looks like ${used} used by ${print}`,
      `You go back to the form of this print with the ${used} filled in. The print isn’t ` +
        'confirmed yet.',
    ];
  }

  const why = notMeasuredText(measures.reason ?? '', preview.before, print);

  return why ? [why, 'You go back to its form and enter the grams there.'] : [];
}
