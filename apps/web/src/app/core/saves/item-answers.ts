import { ApiProblem } from '../api/problem';

export interface ItemFailure {
  id: string;
  problem: ApiProblem;
}

/** What one action on several items did: what worked stays done, the rest stays selected. */
export interface ItemAnswers {
  done: string[];

  /** The server refused these. */
  failed: ItemFailure[];

  /** Still being worked on, or in a state this version doesn't know: read them again. */
  unknown: string[];
}

/**
 * Reads the answer of an action on several items, `{items: [{id, state, problem}]}`. Null when it
 * says nothing per item: then read the list again, and never count the items as done or failed.
 *
 * ASSUMPTION(bulk-answer): no route answers per item yet; this is the shape that was planned.
 */
export function readItemAnswers(result: unknown): ItemAnswers | null {
  const items = (result as { items?: unknown } | null | undefined)?.items;

  if (!Array.isArray(items)) {
    return null;
  }

  const answers: ItemAnswers = { done: [], failed: [], unknown: [] };

  for (const { id, state, problem } of items as {
    id: string;
    state: string;
    problem?: unknown;
  }[]) {
    if (state === 'done') {
      answers.done.push(id);
    } else if (state === 'refused') {
      answers.failed.push({ id, problem: ApiProblem.fromBody(problem) ?? ApiProblem.from(null) });
    } else {
      answers.unknown.push(id);
    }
  }

  return answers;
}
