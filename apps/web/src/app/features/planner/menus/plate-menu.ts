/**
 * The menu of a plate row, by its status (D5, "The menu of a row", boards K26.2 to K26.6 and K61).
 * It only says what is offered; `PlateMenus` does it.
 */
import type { MenuEntry, MenuItem } from '../../../shared/ui/surface';
import type { PlanRow } from '../data/plan-types';
import { ACTION_WORDS, rowAction, type PlateRow, type ServerRow } from '../plates/plate-row';
import { NO_WISHES, pinOf, type DraftWishes } from './draft-wishes';

export interface PlateDoes {
  rowButton(row: ServerRow): void;
  pin(row: ServerRow): void;
  unpin(row: ServerRow): void;
  addFile(row: ServerRow): void;
  chooseSpool(row: ServerRow): void;
  markStarted(row: ServerRow): void;
  markPrinted(row: ServerRow): void;
  leaveOut(row: ServerRow): void;
  addToPlan(row: ServerRow): void;
  printAgain(row: ServerRow): void;
  confirm(row: ServerRow): void;
}

const ENDED = new Set(['finished', 'partly_good', 'failed', 'cancelled']);

/** Without figures the printer can't be told when it ends, so only "Mark as printed" is there. */
const WITHOUT_FIGURES = new Set([
  'no_estimate',
  'needs_new_slice',
  'old_estimate',
  'not_confirmed',
]);

/** Plates that a new slice helps; "Enter" and "Check" are their row's button instead. */
const TAKES_A_FILE = new Set(['no_estimate', 'not_confirmed']);

export function plateMenu(
  row: PlanRow,
  does?: PlateDoes,
  { isProposal = false, onPhone = false, wishes = NO_WISHES as DraftWishes } = {},
): MenuEntry[] {
  const server = (row as PlateRow).server;

  if (!server || !does) {
    return [];
  }

  const item = (text: string, run: () => void, more: Partial<MenuItem> = {}): MenuItem => ({
    text,
    run,
    ...more,
  });

  // On a phone the row has no button of its own: the sheet of the plate has it on top.
  const button = onPhone ? rowAction(row as PlateRow) : null;
  const top = button ? [item(ACTION_WORDS[button], () => does.rowButton(server))] : [];

  const status = server.status;

  if (TAKES_A_FILE.has(status)) {
    top.push(item('Add a sliced file', () => does.addFile(server), { icon: 'folder' }));
  }

  if (status === 'to_confirm') {
    return [
      item('Confirm this print', () => does.confirm(server)),
      item('Print this plate again', () => does.printAgain(server)),
    ];
  }

  if (ENDED.has(status)) {
    const correct: MenuEntry[] = server.attempt_id
      ? [{ text: 'Correct this print', link: `/printer/prints/${server.attempt_id}/change` }]
      : [];

    return [...correct, item('Print this plate again', () => does.printAgain(server))];
  }

  if (status === 'printing') {
    return [
      item('Pin to a place', () => {}, { unavailable: 'It is printing.', icon: 'pin' }),
      item('Choose another spool', () => {}, { unavailable: 'It is printing.', icon: 'spool' }),
    ];
  }

  const wished = wishes.leftOut.get(server.plate.run_id);
  // "Added again" in the draft takes back only what the owner left out, not the planner.
  const isLeftOut =
    wished === true || (status === 'left_out_by_you' ? wished !== false : server.left_out !== null);
  const marks: MenuEntry[] = [];

  if (!isProposal) {
    const noFigures = WITHOUT_FIGURES.has(status) && !server.is_in_accepted_plan;

    if (!noFigures) {
      marks.push(
        item('Mark as started', () => does.markStarted(server), {
          unavailable: status === 'waits_for_slice' ? 'Add the new slice first.' : undefined,
        }),
      );
    }

    marks.push(item('Mark as printed', () => does.markPrinted(server)));
  }

  if (isLeftOut) {
    return [
      ...top,
      item('Add to the plan', () => does.addToPlan(server), { icon: 'plus' }),
      item('Choose another spool', () => does.chooseSpool(server), { icon: 'spool' }),
      ...marks,
    ];
  }

  const pins: MenuEntry[] =
    pinOf(server, wishes) !== null
      ? [
          item('Remove the pin', () => does.unpin(server), { icon: 'pin' }),
          item('Pin to another place', () => does.pin(server), { icon: 'pin' }),
        ]
      : [item('Pin to a place', () => does.pin(server), { icon: 'pin' })];

  return [
    ...top,
    ...pins,
    item('Choose another spool', () => does.chooseSpool(server), { icon: 'spool' }),
    ...marks,
    item('Leave out of the plan', () => does.leaveOut(server), { icon: 'minus' }),
  ];
}
