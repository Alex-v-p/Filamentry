/**
 * What the panel has shown of questions about prints, for one spool. It keeps a question on screen
 * after its answer, and tells the server which prints the owner saw.
 */
import type { PrintInQuestion, WeighPreview } from './weigh-types';

export interface Shown {
  spoolId: string | null;

  running: PrintInQuestion | null;

  measured: PrintInQuestion | null;

  /** Every print of the previews that a question was shown with. */
  attemptIds: string[];

  /** The answer that the latest question was shown with, and the weight it was for. */
  preview: WeighPreview | null;

  weight: string;
}

export const NOTHING_SHOWN: Shown = {
  spoolId: null,
  running: null,
  measured: null,
  attemptIds: [],
  preview: null,
  weight: '',
};

export function withPreview(shown: Shown, preview: WeighPreview, weight: string): Shown {
  const before = shown.spoolId === preview.spool.id ? shown : NOTHING_SHOWN;
  const [first] = preview.prints;
  const { question } = preview;
  // Prints that are only listed take the place of the question about one of them.
  const isListed = question === 'unconfirmed_prints';
  const stillThere = (print: PrintInQuestion | null) =>
    print && !isListed && first?.attempt_id === print.attempt_id ? first : null;
  const isAsked = question !== null && question !== 'below_empty';
  const seen = preview.prints.map((print) => print.attempt_id);

  return {
    spoolId: preview.spool.id,
    running: question === 'print_running' ? first : stillThere(before.running),
    measured: question === 'measured_print' ? first : stillThere(before.measured),
    attemptIds: isAsked ? [...new Set([...before.attemptIds, ...seen])] : before.attemptIds,
    preview,
    weight,
  };
}
