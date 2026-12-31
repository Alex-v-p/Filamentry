/**
 * The question about pieces printed before the first build (docs/design/D10.md, Q24.30 to Q24.33).
 * Pieces of the revision in use are asked about together, those of an earlier one each on their own.
 */
import type { components } from '../../../core/api/generated/api';

export type PiecesQuestion = components['schemas']['OlderPiecesQuestion'];

export type PiecesAnswer = components['schemas']['OlderPiecesAnswer'];

export interface AskedPieces {
  /** Stays the same while the pieces and numbers change. */
  key: string;

  text: string;

  choices: readonly { value: boolean; text: string }[];

  questions: readonly PiecesQuestion[];
}

const IN_USE = 'in-use';

export function askedPieces(questions: readonly PiecesQuestion[]): AskedPieces[] {
  const inUse = questions.filter((question) => question.is_in_use);
  const asked: AskedPieces[] = [];

  if (inUse.length > 0) {
    asked.push({
      key: IN_USE,
      text: `You already printed ${listed(inUse.map(counted))}. ${
        total(inUse) === 1 ? 'Does it' : 'Do they'
      } count for this build?`,
      choices: [
        { value: true, text: 'Yes, use them' },
        { value: false, text: 'No, print everything' },
      ],
      questions: inUse,
    });
  }

  for (const question of questions.filter((one) => !one.is_in_use)) {
    asked.push({
      key: question.revision_id,
      text: `You already printed ${counted(question)} of revision ${question.revision_label}`,
      choices: [
        { value: false, text: 'Print it again with the new revision' },
        { value: true, text: 'Keep the one I have' },
      ],
      questions: [question],
    });
  }

  return asked;
}

/** What goes with the request: the answered questions, with the numbers that were shown. */
export function answersFor(
  asked: readonly AskedPieces[],
  chosen: Readonly<Record<string, boolean>>,
): PiecesAnswer[] {
  return asked.flatMap((one) =>
    one.key in chosen
      ? one.questions.map((question) => ({
          revision_id: question.revision_id,
          use_them: chosen[one.key],
          offered: question.pieces,
        }))
      : [],
  );
}

export function openQuestions(
  asked: readonly AskedPieces[],
  chosen: Readonly<Record<string, boolean>>,
): AskedPieces[] {
  return asked.filter((one) => !(one.key in chosen));
}

export function firstAnswerText(open: number): string {
  return open === 1
    ? 'First answer the question about pieces you already printed.'
    : `First answer the ${open} questions about pieces you already printed.`;
}

/** When a piece went to another build between showing the question and adding (Q24.33). */
export function takenNote(before: readonly PiecesQuestion[], now: readonly PiecesQuestion[]) {
  const names = listed(before.map((question) => question.part_name ?? 'piece'));

  return {
    heading: `The printed ${names} ${before.length === 1 && total(before) === 1 ? 'counts' : 'count'} for another build now`,
    body:
      now.length === 0
        ? `No plan was made. The ${names} ${total(before) === 1 ? 'is' : 'are'} to print now.`
        : 'No plan was made. Answer the question again.',
  };
}

function total(questions: readonly PiecesQuestion[]): number {
  return questions.reduce((sum, question) => sum + question.pieces, 0);
}

function counted(question: PiecesQuestion): string {
  const name = question.part_name ?? question.model_name;

  return `${question.pieces} ${name}`;
}

function listed(words: readonly string[]): string {
  const last = words.at(-1) ?? '';

  return words.length > 1 ? `${words.slice(0, -1).join(', ')} and ${last}` : last;
}
