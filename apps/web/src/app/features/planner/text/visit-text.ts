/** A step of "When you're needed". The server orders the steps; these are only their words. */
import type { VisitView } from '../data/page-types';
import { slotLine } from './slot-line';

type Step = VisitView['steps'][number];

/** `outsidePrint` is a print that isn't a plate of the plan and is still to come off the bed. */
export function stepText(step: Step, outsidePrint: string | null): string {
  const starts = step.starts?.name;
  const takesOff = step.takes_off?.name;
  const check = step.checks_fit_of?.name;

  if (!starts) {
    const last = takesOff ? `Take off ${takesOff}, the last one` : 'Take off the last one';

    return check ? `${last}, and check that it fits` : last;
  }

  if (check) {
    return `Check that ${check} fits, start ${starts}`;
  }

  if (takesOff) {
    return `Take it off, start ${starts}`;
  }

  return outsidePrint ? `Take off ${outsidePrint}, start ${starts}` : `Start ${starts}`;
}

export function loadLines(step: Step): string[] {
  return step.lines.flatMap((line) => {
    if (line.slot_is_loaded || line.slot === null || line.spool === null) {
      return [];
    }

    const spool = [line.spool.label, line.spool.code].filter(Boolean).join(' ');
    const words = line.slot_is_unknown
      ? slotLine({ code: 'unknown', spool, slot: line.slot })
      : line.takes_out
        ? slotLine({
            code: 'taken',
            spool,
            slot: line.slot,
            takeOut: [line.takes_out.label, line.takes_out.code].filter(Boolean).join(' '),
          })
        : slotLine({ code: 'empty', spool, slot: line.slot });

    return words ? [words] : [];
  });
}
