import type { QuickResultPort } from './print-result-forms';
import type { ResultAction, ResultFormInput, ResultFormOutcome } from './result-form-types';

/** Opt-in test double. No production provider fabricates a saved print. */
export function mockQuickResultPort(outcome: ResultFormOutcome | 'repair') {
  const calls: { input: ResultFormInput; action: ResultAction }[] = [];
  const port: QuickResultPort = {
    async commit(input, action) {
      calls.push({ input, action });
      return outcome;
    },
  };
  return { ...port, calls };
}
