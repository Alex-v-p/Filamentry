/** What "Correct the amount" sends, and what is said once it is saved. */
import { Observable, map } from 'rxjs';

import type { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { READING_ONLY } from '../weigh/weigh-form';
import { onSpoolText, roundedGrams, exactGrams } from '../text/amount-text';
import type { CorrectionValues, WeighPreview } from './correction';

type Schemas = components['schemas'];

export type Saved =
  | { kind: 'weighing'; result: Schemas['WeighResult'] }
  // Thrown away and added. No entry: the answer of a look-up is the spool alone.
  | { kind: 'change'; spool: Schemas['SpoolView'] & { event_id?: string } };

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
        ...READING_ONLY,
        stated_net_g: grams!,
        corrects_amount: kind === 'correction',
        note: note.trim() || null,
        when: when ?? (print ? 'not_sure' : null),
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

/** The message, and the entry of Activity that its Undo takes back. */
export function savedChange(
  saved: Saved,
  { kind, grams, when }: CorrectionValues,
  label: string,
): { text: string; eventId: string | undefined } {
  let text = `${label} saved`;
  const eventId = saved.kind === 'weighing' ? saved.result.event_id : saved.spool.event_id;

  if (saved.kind === 'change' && kind === 'disposal') {
    const left = saved.spool.net_g;
    const rest = left === null ? '' : `, ${roundedGrams(left, 'onSpool')} left`;

    text = `${exactGrams(grams)} taken off ${label}${rest}`;
  } else if (saved.kind === 'weighing' && saved.result.not_counted) {
    const amount = onSpoolText(saved.result.after).replace('At most', 'at most');

    text = `${label}: ${amount}. This weighing isn’t counted`;
  } else if (saved.kind === 'weighing' && kind === 'correction' && when !== 'after_start') {
    text = `${label} set to ≈${exactGrams(grams)}`;
  }

  return { text, eventId };
}
