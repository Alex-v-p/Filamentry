import { inject } from '@angular/core';
import { map } from 'rxjs';
import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { sumGrams } from '../../../core/format/grams';
import { draftRequest } from './request';
import { startingAnswers } from './result-controller';
import type { ResultFormInput } from './result-form-types';

/** Snapshot of the actual result form. Use the same basis on the button and on the write. */
export function cardFacts(
  subject: () => { run: string; revision?: string; attempt?: string | null } | undefined,
) {
  const api = inject(ApiClient);
  return createResource({
    params: subject,
    load: ({ run, attempt }) => {
      const input: ResultFormInput = { use: 'log', about: { plannedRunId: run } };
      const facts = attempt
        ? api.get('/api/v1/printer/attempts/{attempt_id}/form', { path: { attempt_id: attempt } })
        : api.post('/api/v1/printer/attempts/draft-form', {
            body: draftRequest(input, startingAnswers(input)),
          });
      return facts.pipe(
        map((value) => {
          const used = sumGrams(value.lines.map((line) => line.estimate_g));
          const displayed = {
            channels: value.lines.map((line) => line.channel),
            ids: value.lines.map((line) => line.spool?.spool_id ?? ''),
            spools: value.lines.map((line) => line.spool?.label ?? ''),
            pieces: value.parts.reduce((n, part) => n + part.copies, 0) || null,
            grams:
              used.unknownCount || !used.knownCount
                ? null
                : (used.known?.replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '') ?? null),
          };
          return {
            run,
            attempt,
            basis: value.basis,
            version: value.version ?? undefined,
            displayed,
          };
        }),
      );
    },
  });
}

/** Keep a card actionable while its full print draft is still loading. */
export function displayedSpools(lines: { id: string; label: string; channel: number | null }[]) {
  return {
    spools: lines.map((line) => line.label),
    ...(lines.length
      ? { ids: lines.map((line) => line.id), channels: lines.map((line) => line.channel) }
      : {}),
  };
}
