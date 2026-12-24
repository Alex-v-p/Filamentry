/** What "Correct the amount" sends, and what is said once it is saved. */
import { Observable, map } from 'rxjs';

import type { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { onSpoolText, roundedGrams } from '../text/amount-text';
import type { CorrectionValues, WeighPreview } from './correction';
import { exactGrams } from './preview-grams';
import type { SpoolEntry } from './spool-changes';

type Schemas = components['schemas'];

export type Saved =
  | { kind: 'weighing'; result: Schemas['WeighResult'] }
  | { kind: 'change'; spool: Schemas['SpoolView'] };

/** What the dialog showed when the save was pressed. */
export interface Shown {
  preview: WeighPreview | undefined;

  print: Schemas['PrintInQuestion'] | null;
}

export function sendCorrection(
  api: ApiClient,
  spoolId: string,
  request: { values: CorrectionValues; idempotencyKey: string },
  { preview, print }: Shown,
): Observable<Saved> {
  const { kind, grams, note, when, answeredPrint } = request.values;
  const { idempotencyKey } = request;
  const path = { spool_id: spoolId };

  if (kind === 'disposal' || kind === 'receipt') {
    return api
      .post('/api/v1/spools/{spool_id}/adjustments', {
        path,
        body: { kind, grams: grams!, reason: note.trim() },
        idempotencyKey,
      })
      .pipe(map((spool): Saved => ({ kind: 'change', spool })));
  }

  return api
    .post('/api/v1/filament/spools/{spool_id}/weigh-ins', {
      path,
      body: {
        stated_net_g: grams!,
        corrects_amount: kind === 'correction',
        note: note.trim() || null,
        when,
        // The answer's own print first: a form opened again may not have asked for it yet.
        seen_question: answeredPrint ? 'print_running' : (preview?.question ?? null),
        seen_attempt_id: answeredPrint ?? print?.attempt_id ?? null,
        seen_attempt_ids: preview?.prints.map((one) => one.attempt_id) ?? [],
        // A typed number is what the owner means, so a heavier one needs no second question.
        heavier_is_right: true,
      },
      idempotencyKey,
    })
    .pipe(map((result): Saved => ({ kind: 'weighing', result })));
}

/** The message, and the entries of Activity that its Undo looks among. */
export function savedChange(
  saved: Saved,
  { kind, grams, when }: CorrectionValues,
  label: string,
): { text: string; entries: SpoolEntry[]; eventId: string | undefined } {
  let text = `${label} saved`;
  let entries: SpoolEntry[] = ['ledger.adjusted', 'spool.amount_estimated', 'spool.weighed'];
  // A new amount names its own entry; thrown away and added have to be looked up.
  const eventId = saved.kind === 'weighing' ? saved.result.event_id : undefined;

  if (saved.kind === 'change' && kind === 'disposal') {
    const left = saved.spool.net_g;
    const rest = left === null ? '' : `, ${roundedGrams(left, 'onSpool')} left`;

    text = `${exactGrams(grams)} taken off ${label}${rest}`;
    entries = ['ledger.adjusted'];
  } else if (saved.kind === 'weighing' && saved.result.not_counted) {
    const amount = onSpoolText(saved.result.after).replace('At most', 'at most');

    text = `${label}: ${amount}. This weighing isn’t counted`;
  } else if (saved.kind === 'weighing' && kind === 'correction' && when !== 'after_start') {
    text = `${label} set to ${exactGrams(grams)}, rough`;
  }

  return { text, entries, eventId };
}
