import { Observable, lastValueFrom } from 'rxjs';

import { ApiProblem } from '../../../core/api/problem';

export interface BulkFailure {
  id: string;
  problem: ApiProblem;
}

export interface BulkResult {
  done: string[];
  failed: BulkFailure[];
}

/** Bulk actions run per item, one after the other: what worked stays done. */
export async function runBulk(
  ids: Iterable<string>,
  action: (id: string) => Observable<unknown>,
): Promise<BulkResult> {
  const result: BulkResult = { done: [], failed: [] };

  for (const id of ids) {
    try {
      await lastValueFrom(action(id), { defaultValue: undefined });
      result.done.push(id);
    } catch (error) {
      result.failed.push({ id, problem: ApiProblem.from(error) });
    }
  }

  return result;
}
