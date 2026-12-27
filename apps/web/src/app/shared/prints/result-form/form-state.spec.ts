import { NO_ANSWERS } from './answers';
import { formState } from './form-state';
import type { FormContext } from './form-state';
import { facts } from './result-form-testing';

function part(revisionId: string, asksFit: boolean, good: number | null) {
  return {
    revision_id: revisionId,
    model_name: 'NAS enclosure',
    part_name: revisionId,
    revision_label: null,
    copies: 1,
    good,
    failed: good === null ? null : 1 - good,
    fit: null,
    asks_fit: asksFit,
  };
}

it('asks about the fit only under a good part that the plan waits for', () => {
  const context: FormContext = {
    input: { use: 'confirm', printId: 'print' },
    facts: facts({ parts: [part('Hood', true, 1), part('Grille', false, 1)] }),
    attempt: null,
  };

  const shown = (answers = NO_ANSWERS) => formState(context, answers).parts.map((p) => p.showsFit);

  expect(shown()).toEqual([true, false]);
  expect(shown({ ...NO_ANSWERS, result: 'failed' })).toEqual([false, false]);
});
