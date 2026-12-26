/** Which fields a form has, per use (D6, "Fields, always in this order"). */
import type { Choice } from './answers';
import type { ResultFormInput } from './result-form-types';

export interface ShownFieldsInput {
  use: ResultFormInput['use'];

  result: Choice | null;

  /** Several parts, or several pieces of one part. */
  hasSeveralPieces: boolean;

  /** A print logged by hand, or one that is being logged. */
  isByHand: boolean;

  /** A print logged by hand as "Still printing" that now gets its result. */
  isRunning: boolean;

  /** A fit was saved before. */
  hasSavedFit: boolean;

  asksFit: boolean;

  /** The server offers a weighing from here: the print isn't counted yet. */
  canWeigh: boolean;
}

export interface ShownFields {
  printed: boolean;
  parts: boolean;
  fit: boolean;
  times: boolean;
  /** Only the spools, without grams, under "Spool in use". */
  spoolOnly: boolean;
  photo: boolean;
  cameraPicture: boolean;
  weigh: boolean;
}

export function shownFields(input: ShownFieldsInput): ShownFields {
  const isStillPrinting = input.result === 'running';
  const asksFit = input.asksFit && !input.hasSeveralPieces;
  const fitShows =
    asksFit && (input.result === 'good' || (input.use === 'change' && input.hasSavedFit));

  return {
    printed: input.use === 'log',
    parts: input.hasSeveralPieces && !isStillPrinting,
    fit: fitShows,
    times: input.use === 'log' || (input.use === 'change' && input.isByHand) || input.isRunning,
    spoolOnly: isStillPrinting,
    photo: !isStillPrinting,
    cameraPicture: input.use !== 'log' && !input.isByHand,
    weigh: input.use === 'confirm' && input.canWeigh,
  };
}
