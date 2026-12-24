/**
 * What the panel has shown of questions about prints, for one spool. It keeps a question on screen
 * after its answer, and tells the server which prints the owner saw.
 */
import type { PrintInQuestion, WeighPreview } from './weigh-types';

/** What is on the scale, as typed: the grams of a question only hold for these. */
export interface Entered {
  weight: string;

  tare: string;
}

/** The prints that the answers in the form are about. */
export interface AnsweredPrints {
  when: string | null;

  use: string | null;
}

export interface Shown {
  spoolId: string | null;

  running: PrintInQuestion | null;

  measured: PrintInQuestion | null;

  /** Every print of the previews that a question was shown with. */
  attemptIds: string[];

  /** The latest answer of the server, and what it was for. */
  preview: WeighPreview | null;

  entered: Entered | null;
}

export const NOTHING_SHOWN: Shown = {
  spoolId: null,
  running: null,
  measured: null,
  attemptIds: [],
  preview: null,
  entered: null,
};

export function withPreview(
  shown: Shown,
  preview: WeighPreview,
  entered: Entered,
  answered: AnsweredPrints,
): Shown {
  const before = shown.spoolId === preview.spool.id ? shown : NOTHING_SHOWN;
  const { question } = preview;
  const isAsked = question !== null && question !== 'below_empty';
  const seen = preview.prints.map((print) => print.attempt_id);

  return {
    spoolId: preview.spool.id,
    ...printInQuestion(before, preview, answered),
    attemptIds: isAsked ? [...new Set([...before.attemptIds, ...seen])] : before.attemptIds,
    preview,
    entered,
  };
}

/** At most one of the two: a print that is running isn't measured yet. */
function printInQuestion(
  before: Shown,
  { question, prints }: WeighPreview,
  answered: AnsweredPrints,
): Pick<Shown, 'running' | 'measured'> {
  const first = prints.at(0) ?? null;

  switch (question) {
    case 'print_running':
      return { running: first, measured: null };

    case 'measured_print':
      return { running: null, measured: first };

    // Prints that are only listed take the place of the question about one of them.
    case 'unconfirmed_prints':
      return { running: null, measured: null };
  }

  // Answered: the question stays on screen while the server still names its print. A form that was
  // opened again only knows the print from the answer.
  const stillThere = (attemptId: string | null) =>
    first && first.attempt_id === attemptId ? first : null;
  const running = stillThere(before.running?.attempt_id ?? answered.when);
  const isMeasuring = !running && question !== 'below_empty';

  return {
    running,
    measured: isMeasuring ? stillThere(before.measured?.attempt_id ?? answered.use) : null,
  };
}
