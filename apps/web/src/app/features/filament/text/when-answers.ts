/**
 * The answers to "When did you weigh it?" while a print uses the spool (D4, "After weighing during
 * a print"). The weigh panel and "Correct the amount" (H18.18) both offer this table; each adds its
 * own words about what happens to the number.
 */
import type { components } from '../../../core/api/generated/api';

export interface WhenAnswer {
  value: components['schemas']['WeighedWhen'];

  text: string;

  detail: string | null;
}

/** `canHaveEnded`: the printer's last status is old, so "After it ended" is possible. */
export function whenAnswers(canHaveEnded: boolean): WhenAnswer[] {
  const answers: WhenAnswer[] = [
    { value: 'before', text: 'Before the print started', detail: null },
    {
      value: 'after_start',
      text: 'After it started',
      detail: 'The rest of the print will still come off',
    },
    {
      value: 'after_end',
      text: 'After it ended',
      detail: 'The whole print is already in this weighing',
    },
    { value: 'not_sure', text: 'I’m not sure', detail: null },
  ];

  return answers.filter((answer) => answer.value !== 'after_end' || canHaveEnded);
}
