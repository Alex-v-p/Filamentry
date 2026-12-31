/** The values of the slot drawer and what is sent of them. */
import { applyWhen, validate } from '@angular/forms/signals';
import { Observable, of } from 'rxjs';

import { LocalDay, LocalTime, createEditForm } from '../../../shared/ui/forms';
import type { SlotAddress } from '../data/filament-types';
import { SinceWhen, earlierInstant, earlierProblem } from './slot-since';
import type { SlotChangeRequest, SlotChanged, SlotContent } from './slot-types';

const SPOOL_REFUSALS = new Set([
  'spool_in_other_slot',
  'spool_not_found',
  'spool_retired',
  'demo_print_own_spool',
  'own_print_demo_spool',
]);

export interface SlotValues {
  content: SlotContent | null;

  spoolId: string | null;

  /** For the message after saving. */
  spoolName: string;

  /** For a spool that is in another slot: move it here, or pick another one. */
  move: 'move' | 'other' | null;

  when: SinceWhen;

  day: LocalDay | null;

  time: LocalTime | null;

  printerId: string | null;

  basis: string | null;
}

export const NEW_SLOT_VALUES: SlotValues = {
  content: null,
  spoolId: null,
  spoolName: '',
  move: null,
  when: 'now',
  day: null,
  time: null,
  printerId: null,
  basis: null,
};

/** Null while there is nothing that can be asked or sent. */
export function slotRequest(values: SlotValues, slot: SlotAddress): SlotChangeRequest | null {
  const { content, spoolId, printerId, when } = values;
  const since = when === 'earlier' ? earlierInstant(values.day, values.time) : null;

  if (!content || !printerId || (content === 'spool' && !spoolId)) {
    return null;
  }

  if (when === 'earlier' && since === null) {
    return null;
  }

  return {
    printer_id: printerId,
    slot_kind: slot === 'holder' ? 'external' : 'feeder',
    channel: slot === 'holder' ? null : slot,
    content,
    spool_id: content === 'spool' ? spoolId : null,
    since,
    since_unknown: when === 'unknown',
    move: values.move === 'move',
    ...(values.basis ? { basis: values.basis } : {}),
  };
}

export interface SlotFormOptions {
  slot: SlotAddress;

  /** The server's present; null before the slots are read. */
  now: () => string | null;

  /** The latest change of this slot or of the one the spool comes from. */
  lastChange: (selection: Pick<SlotValues, 'content' | 'spoolId'>) => string | null;

  needsMove: () => boolean;

  rejectedBasis: () => string | null;

  slotsChanged: () => void;

  send: (request: SlotChangeRequest, key: string) => Observable<SlotChanged>;

  reopen: () => void;

  saved: (changed: SlotChanged) => void;
}

/** Call in an injection context. */
export function createSlotForm(options: SlotFormOptions) {
  // These follow from another field, or are not the owner's change.
  const same = () => true;

  return createEditForm<SlotValues, SlotChanged>({
    id: `filament-slot-${options.slot}`,
    record: { values: NEW_SLOT_VALUES, version: null },
    fields: {
      content: { label: 'New spool', noun: 'the spool' },
      spoolId: { label: 'New spool', noun: 'the spool' },
      spoolName: { label: 'Name', noun: 'the name', same },
      move: { label: 'What do you want to do?', noun: 'the answer' },
      when: { label: 'Since when?', noun: 'the time' },
      day: { label: 'Day', noun: 'the day' },
      time: { label: 'Time', noun: 'the time' },
      printerId: { label: 'Printer', noun: 'the printer', same },
      basis: { label: 'Slots', noun: 'the slots', same },
    },
    rules: (path) => {
      validate(path.content, ({ value, valueOf }) => {
        const isChosen = value() === 'spool' ? valueOf(path.spoolId) !== null : value() !== null;

        if (!isChosen) {
          return { kind: 'choose', message: 'Choose a spool.' };
        }

        const basis = valueOf(path.basis);
        return basis !== null && basis === options.rejectedBasis()
          ? { kind: 'slot-changed', message: 'Choose again after the slots reload.' }
          : null;
      });
      validate(path.move, ({ value, valueOf }) =>
        value() !== 'move' && valueOf(path.content) === 'spool' && options.needsMove()
          ? { kind: 'move', message: 'Choose to move the spool or pick another one.' }
          : null,
      );
      applyWhen(
        path,
        ({ value }) => value().when === 'earlier',
        (earlier) => {
          validate(earlier.day, ({ value }) =>
            value() === null ? { kind: 'no-day', message: 'Enter the day.' } : null,
          );
        },
      );
      validate(path.time, ({ value, valueOf }) => {
        const now = options.now();

        if (valueOf(path.when) !== 'earlier' || now === null) {
          return null;
        }

        const lastChange = options.lastChange({
          content: valueOf(path.content),
          spoolId: valueOf(path.spoolId),
        });
        const problem = earlierProblem(valueOf(path.day), value(), now, lastChange);

        return problem ? { kind: 'since', message: problem } : null;
      });
    },
    explain: (problem) => {
      if (problem.code === 'slot_changed') {
        options.slotsChanged();
      }

      if (!SPOOL_REFUSALS.has(problem.code)) {
        return null;
      }

      // These errors belong to the spool's ID, even though the API points at its content choice.
      const message = problem.fieldErrors
        .filter((error) => error.field === 'content')
        .map((error) => error.message)
        .join(' ');
      return message ? { content: undefined, spoolId: { message } } : null;
    },
    send: ({ values, idempotencyKey, override_tokens = [] }) => {
      const request = slotRequest(values, options.slot)!;
      return options.send(
        override_tokens.length ? { ...request, override_tokens } : request,
        idempotencyKey,
      );
    },
    readStored: (result) => of(result as unknown as SlotChanged),
    whenClosed: {
      name: () => 'the slot',
      about: options.slot === 'holder' ? 'Spool holder' : `Slot ${options.slot}`,
      reopen: options.reopen,
      saved: options.saved,
    },
    onSaved: options.saved,
  });
}
