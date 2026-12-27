import { ApiProblem } from '../../../core/api/problem';
import type { ModelPageView, Revision } from './model-types';

/** For a form that reads its revision again: one that is missing was deleted on another device. */
export function revisionIn(page: ModelPageView, revisionId: string): Revision {
  const revision = page.revisions.find((one) => one.id === revisionId);

  if (!revision) {
    throw new ApiProblem({
      kind: 'problem',
      status: 404,
      code: 'not_found',
      detail: 'That revision isn’t there any more.',
    });
  }

  return revision;
}
