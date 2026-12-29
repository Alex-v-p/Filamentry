import { NO_ANSWERS } from './answers';
import { formState } from './form-state';
import type { FormContext } from './form-state';
import { confirmRequest } from './request';
import { attempt, facts } from './result-form-testing';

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

it('clears just the edited piece count on a partial print', () => {
  const context: FormContext = {
    input: { use: 'change', printId: 'print' },
    facts: facts({ parts: [part('Hood', false, 1), part('Grille', false, 0)] }),
    attempt: { ...attempt, owner_result: 'partly_good' },
  };
  const answers = {
    ...NO_ANSWERS,
    result: 'partly_good' as const,
    parts: { Hood: { good: null } },
  };
  const request = confirmRequest(context, formState(context, answers), answers);
  expect(request.contents).toEqual([{ revision_id: 'Hood', good: null, failed: null }]);
});
