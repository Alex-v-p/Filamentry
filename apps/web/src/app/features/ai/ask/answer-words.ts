import type { Question, QuestionSubject } from '../../../core/ai/ask';
import type { components } from '../../../core/api/generated/api';
import { formatDuration } from '../../../core/format/duration';
import { formatDate, formatDateTime } from '../../../core/format/instant';
import { groupThousands } from '../../../shared/ui/numbers/amounts';

type Schemas = components['schemas'];

export type Line = Schemas['Line'];

const OUTCOMES = {
  cancelled: 'Question cancelled',
  no_answer: 'The AI node doesn’t answer',
  no_longer_kept: 'This answer is no longer kept',
  no_sample_answer: 'The sample AI has no answer for this',
  no_source: 'I can’t answer from what Filamentry knows',
  not_about_the_app: 'This isn’t about Filamentry',
  printer_command: 'Filamentry only watches the printer',
  sample_only: 'The sample AI only knows the sample data',
  suggest_tags: 'Suggested tags',
  too_late: 'The answer took too long',
  unusable_reply: 'The reply couldn’t be used',
  which_one: 'Which one do you mean?',
} satisfies Partial<Record<Schemas['QuestionOutcome'], string>>;

const STEPS: Readonly<Record<string, string>> = {
  reading_question: 'Reading your question',
  asking_planner: 'Asking the planner',
  writing_answer: 'Writing the answer',
};

export function questionMessage(question: Question): string {
  if (question.status === 'queued') {
    const { questions_before: before, longest_wait_s: seconds } = question;

    if (before && seconds !== null) {
      const questions = before === 1 ? 'question' : 'questions';
      return `${before} ${questions} before yours, within ${formatDuration(seconds)}`;
    }

    return 'Waiting for its turn';
  }

  if (question.status === 'running') {
    return (question.doing && STEPS[question.doing]) || 'Making an answer';
  }

  const outcome = question.outcome;

  return outcome && Object.hasOwn(OUTCOMES, outcome)
    ? OUTCOMES[outcome as keyof typeof OUTCOMES]
    : 'Answer';
}

export function keptSubject(question: Question): QuestionSubject | null {
  const subject = question.subject;

  if (subject?.kind === 'model' || subject?.kind === 'plan' || subject?.kind === 'print') {
    return { kind: subject.kind, id: subject.id };
  }

  return null;
}

export function valueWords({ kind, value }: Schemas['AnswerValue']): string {
  switch (kind) {
    case 'grams':
      return `${groupThousands(value)} g`;
    case 'millimetres':
      return `${groupThousands(value)} mm`;
    case 'percent':
      return `${value} %`;
    case 'count':
      return groupThousands(value);
    case 'seconds':
      return formatDuration(Number(value)) ?? 'Not known';
    case 'bytes':
      return `${groupThousands(value)} bytes`;
    case 'day':
      return formatDate(`${value}T12:00:00Z`) ?? 'Not known';
    case 'instant':
      return formatDateTime(value) ?? 'Not known';
    case 'words':
      return value;
  }
}
