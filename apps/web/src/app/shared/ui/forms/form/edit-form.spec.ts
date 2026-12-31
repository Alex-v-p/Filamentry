import {
  EnvironmentInjector,
  createEnvironmentInjector,
  runInInjectionContext,
} from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { validate } from '@angular/forms/signals';
import { NEVER, Observable, of, throwError } from 'rxjs';

import { ApiProblem } from '../../../../core/api/problem';
import { PendingSaves } from '../../../../core/saves/pending-saves';
import { fakeSaving, forgetKeptSaves } from '../../../../core/saves/save-testing';
import { UnsavedChanges } from '../../surface';
import { typedMistake } from '../fields/field-base';
import { sameGrams } from '../values/grams-text';
import { nameRule } from '../values/text-rules';
import { createEditForm } from './edit-form';
import { CurrentRecord, EditFormOptions, SaveRequest } from './edit-form-types';

interface Values {
  name: string;
  notes: string;
  weight: string | null;
  password: string;
}

type Server = CurrentRecord<Values>;

const START: Values = {
  name: 'Split Ethernet sleeve',
  notes: '',
  weight: '359.000',
  password: '',
};

function refused(
  code: string,
  status = 409,
  fieldErrors: { field: string; message: string }[] = [],
) {
  return new ApiProblem({
    kind: 'problem',
    status,
    code,
    detail: 'Reload and try again.',
    fieldErrors,
  });
}

let session: ReturnType<typeof fakeSaving>['session'];

/** A server with one record and version numbers, as every editable record has. */
function createServer() {
  const server = {
    record: { values: START, version: 1, changedAt: null } as Server,
    requests: [] as SaveRequest<Values>[],

    changeElsewhere(values: Partial<Values>): void {
      server.record = {
        values: { ...server.record.values, ...values },
        version: server.record.version! + 1,
        changedAt: '2026-01-15T17:14:00Z',
      };
    },

    save(request: SaveRequest<Values>): Observable<Server> {
      server.requests.push(request);

      if (request.version !== server.record.version) {
        return throwError(() => refused('changed_elsewhere'));
      }

      server.record = {
        values: { ...server.record.values, ...request.changes },
        version: server.record.version! + 1,
        changedAt: null,
      };

      return of(server.record);
    },
  };

  return server;
}

/** As "Sign out anyway" does: the session is over before the forms are told. */
function signOut(): void {
  session.set('signed_out');
  TestBed.inject(UnsavedChanges).discardAll();
  TestBed.inject(PendingSaves).discardAll();
  TestBed.tick();
}

/** A check of two fields that don't form a group. */
const noNotesWithSleeve: EditFormOptions<Values, Server>['rules'] = (path) =>
  validate(path.notes, ({ value, valueOf }) =>
    value() !== '' && valueOf(path.name) === 'Sleeve'
      ? { kind: 'no-notes', message: 'A sleeve has no notes.' }
      : null,
  );

function setup(overrides: Partial<EditFormOptions<Values, Server>> = {}) {
  const server = createServer();
  const events: string[] = [];
  const pages: EnvironmentInjector[] = [];
  const open = (record: Server = server.record) => {
    const page = createEnvironmentInjector([], TestBed.inject(EnvironmentInjector));

    pages.push(page);

    return runInInjectionContext(page, () =>
      createEditForm<Values, Server>({
        id: 'edit-model-1',
        subject: 'Black E',
        record,
        fields: {
          name: { label: 'Name', noun: 'the name' },
          notes: { label: 'Notes', noun: 'the notes', plural: true },
          weight: { label: 'Weight', noun: 'the weight', same: sameGrams },
          password: { label: 'Password', noun: 'the password', secret: true },
        },
        rules: (path) => nameRule(path.name, 'Give the model a name.'),
        send: (request) => server.save(request),
        readCurrent: () => of(server.record),
        readSaved: (saved) => saved,
        readStored: () => of(server.record),
        whenClosed: {
          name: ({ name }) => name,
          about: 'Model',
          reopen: () => undefined,
          saved: () => undefined,
        },
        onSaved: () => events.push('saved'),
        onKeptOther: () => events.push('kept other'),
        ...overrides,
      }),
    );
  };
  const form = open();

  return {
    server,
    events,
    form,
    open,

    /** As when the sign-in page takes the place of the page. */
    leavePage: () => pages.splice(0).forEach((page) => page.destroy()),
    type: (values: Partial<Values>) => {
      for (const [key, value] of Object.entries(values)) {
        form.fields[key as 'name']().value.set(value as string);
      }

      TestBed.tick();
    },
  };
}

describe('createEditForm', () => {
  beforeEach(() => {
    sessionStorage.clear();

    const saving = fakeSaving();

    session = saving.session;
    TestBed.configureTestingModule({ providers: saving.providers });
  });

  afterEach(() => {
    forgetKeptSaves();
    vi.useRealTimers();
  });

  describe('changed', () => {
    it('compares with the loaded values, so putting the old one back is no change', () => {
      const { form, type } = setup();
      const unsaved = TestBed.inject(UnsavedChanges);

      type({ name: 'Sleeve', weight: '356.00' });
      expect(unsaved.sentence()).toBe('You changed the name and the weight of Black E.');

      type({ name: 'Split Ethernet sleeve', weight: '359.00' });
      expect(form.changed()).toBe(false);
      expect(unsaved.sentence()).toBeNull();
    });

    it('is over after discarding', () => {
      const { form, type } = setup();

      type({ name: 'Sleeve' });
      form.discard();

      expect(form.values().name).toBe('Split Ethernet sleeve');
      expect(form.changed()).toBe(false);
    });
  });

  describe('saving', () => {
    it('sends only what changed, without the spaces around it, and starts again from the answer', async () => {
      const { form, server, events, type } = setup();

      type({ name: '  Sleeve ' });
      expect(await form.save()).toBe('saved');

      expect(server.requests[0]).toMatchObject({ version: 1, changes: { name: 'Sleeve' } });
      expect(form.values().name).toBe('Sleeve');
      expect(form.changed()).toBe(false);
      expect(form.savedAt()).not.toBeNull();
      expect(events).toEqual(['saved']);

      type({ name: 'Sleeve 2' });
      expect(form.savedAt()).toBeNull();
      await form.save();
      expect(server.requests[1].version).toBe(2);
    });

    it('sends nothing with a mistake', async () => {
      const { form, server, type } = setup();

      type({ name: ' ' });

      expect(await form.save()).toBe('invalid');
      expect(server.requests).toHaveLength(0);
      expect(form.mistakes().map(({ text }) => text)).toEqual(['Name: give the model a name']);
    });

    it('does not send twice while saving', async () => {
      let sent = 0;
      const { form } = setup({
        send: () => {
          sent += 1;
          return NEVER;
        },
      });

      void form.save();
      expect(await form.save()).toBe('busy');
      expect(sent).toBe(1);
    });

    it('says after 10 s that it takes long', async () => {
      vi.useFakeTimers();

      const { form, type } = setup({ send: () => NEVER });

      type({ name: 'Sleeve' });
      void form.save();
      TestBed.tick();
      await vi.advanceTimersByTimeAsync(10_000);

      expect(form.slow()).toBe(true);
    });

    it('shows a refusal at its field until that value changes', async () => {
      const { form, type } = setup({
        send: () => throwError(() => refused('name_taken')),
        explain: ({ code }) =>
          code === 'name_taken' ? { name: { message: 'You already have a Black A.' } } : null,
      });

      type({ name: 'Black A' });
      expect(await form.save()).toBe('invalid');
      expect(form.fields.name().errors()[0].message).toBe('You already have a Black A.');

      type({ name: 'Black E' });
      expect(form.fields.name().errors()).toEqual([]);
    });

    it('says when the record is gone, and keeps the text', async () => {
      const { form, type } = setup({ send: () => throwError(() => refused('not_found', 404)) });

      type({ name: 'Sleeve' });

      expect(await form.save()).toBe('gone');
      expect(form.gone()).toBe(true);
      expect(form.typedText()).toBe('Name: Sleeve');
    });
  });

  describe('changed on another device', () => {
    it('combines different fields without asking', async () => {
      const { form, server, type } = setup();

      type({ name: 'Network cable sleeve' });
      server.changeElsewhere({ notes: 'Tight fit' });

      expect(await form.save()).toBe('saved');
      expect(server.record.values).toMatchObject({
        name: 'Network cable sleeve',
        notes: 'Tight fit',
      });
      expect(form.values().notes).toBe('Tight fit');
    });

    it('does not save when the newest version can’t be read, and says why', async () => {
      const { form, server, type } = setup({
        readCurrent: () => throwError(() => refused('database_not_ready', 503)),
      });

      type({ name: 'Mine' });
      server.changeElsewhere({ notes: 'Theirs' });

      expect(await form.save()).toBe('failed');
      expect(form.problem()?.code).toBe('database_not_ready');
      expect(form.values().name).toBe('Mine');
      expect(server.requests).toHaveLength(1);
    });

    it('stops after a few newer versions in a row, and the next save goes on from there', async () => {
      let isBusy = true;
      const { form, server, type } = setup({
        send: (request) => {
          if (isBusy) {
            server.changeElsewhere({ notes: `Theirs ${server.record.version}` });
          }

          return server.save(request);
        },
      });

      type({ name: 'Mine' });

      expect(await form.save()).toBe('failed');
      expect(server.requests).toHaveLength(4);
      expect(form.problem()?.code).toBe('keeps_changing');
      expect(new Set(server.requests.map((request) => request.idempotencyKey)).size).toBe(4);
      expect(form.changed()).toBe(true);

      isBusy = false;
      expect(await form.save()).toBe('saved');
      expect(server.record.values).toMatchObject({ name: 'Mine', notes: 'Theirs 4' });
    });

    it('asks about the same field, and "Use mine" saves over the newer version', async () => {
      const { form, server, events, type } = setup();

      type({ name: 'Network cable sleeve', notes: 'Mine' });
      server.changeElsewhere({ name: 'Wall sleeve for Ethernet' });

      expect(await form.save()).toBe('asking');
      expect(form.question()).toMatchObject({
        changedAt: '2026-01-15T17:14:00Z',
        conflicts: [
          {
            key: 'name',
            mine: 'Network cable sleeve',
            theirs: 'Wall sleeve for Ethernet',
            before: 'Split Ethernet sleeve',
          },
        ],
      });

      expect(await form.useMine()).toBe('saved');
      expect(server.record.values).toMatchObject({ name: 'Network cable sleeve', notes: 'Mine' });
      expect(server.requests.at(-1)?.notUsed).toEqual({ name: 'Wall sleeve for Ethernet' });
      expect(form.question()).toBeNull();
      expect(events).toEqual(['saved']);
    });

    it('asks again with the newest value when it changed again', async () => {
      const { form, server, type } = setup();

      type({ name: 'Mine' });
      server.changeElsewhere({ name: 'Second' });
      await form.save();
      server.changeElsewhere({ name: 'Third' });

      expect(await form.useMine()).toBe('asking');
      expect(form.question()?.conflicts[0]).toMatchObject({ theirs: 'Third', before: 'Second' });
      expect(await form.useMine()).toBe('saved');
      expect(server.record.values.name).toBe('Mine');
    });

    it('keeps the other value with "Use the other", and still saves the rest', async () => {
      const { form, server, events, type } = setup();

      type({ name: 'Mine', notes: 'Mine too' });
      server.changeElsewhere({ name: 'Theirs' });
      await form.save();

      expect(await form.useOther()).toBe('kept_other');
      expect(server.record.values).toMatchObject({ name: 'Theirs', notes: 'Mine too' });
      expect(form.values().name).toBe('Theirs');
      expect(events).toEqual(['kept other']);
    });

    it('sends the value that was not used too when nothing else changed', async () => {
      const { form, server, type } = setup();

      type({ name: 'Mine' });
      server.changeElsewhere({ name: 'Theirs' });
      await form.save();

      expect(await form.useOther()).toBe('kept_other');
      expect(server.requests.at(-1)).toMatchObject({ changes: {}, notUsed: { name: 'Mine' } });
      expect(form.changed()).toBe(false);
      expect(form.savedAt()).not.toBeNull();
    });

    it('asks again when the value changed again before "Use the other" was sent', async () => {
      const { form, server, type } = setup();

      type({ name: 'Mine' });
      server.changeElsewhere({ name: 'Second' });
      await form.save();
      server.changeElsewhere({ name: 'Third' });

      expect(await form.useOther()).toBe('asking');
      expect(form.question()?.conflicts).toMatchObject([
        { mine: 'Mine', theirs: 'Third', before: 'Second' },
      ]);
      expect(await form.useOther()).toBe('kept_other');
      expect(server.record.values.name).toBe('Third');
      expect(server.requests.at(-1)?.notUsed).toEqual({ name: 'Mine' });
    });

    it('asks about everything in question again when one of the values changed again', async () => {
      const { form, server, type } = setup();

      type({ name: 'Mine', notes: 'Mine' });
      server.changeElsewhere({ name: 'Second', notes: 'Theirs' });
      await form.save();
      server.changeElsewhere({ name: 'Third' });

      expect(await form.useMine()).toBe('asking');
      expect(form.question()?.conflicts).toMatchObject([
        { key: 'name', mine: 'Mine', theirs: 'Third' },
        { key: 'notes', mine: 'Mine', theirs: 'Theirs' },
      ]);
      expect(await form.useMine()).toBe('saved');
      expect(server.requests.at(-1)?.notUsed).toEqual({ name: 'Third', notes: 'Theirs' });
    });

    it.each([
      { choice: 'useMine', outcome: 'saved', name: 'Mine', notUsed: 'Theirs' },
      { choice: 'useOther', outcome: 'kept_other', name: 'Theirs', notUsed: 'Mine' },
    ] as const)(
      'keeps the question when other fields keep changing after $choice',
      async ({ choice, outcome, name, notUsed }) => {
        let isBusy = false;
        const { form, server, type } = setup({
          send: (request) => {
            if (isBusy) {
              server.changeElsewhere({ notes: `Theirs ${server.record.version}` });
            }

            return server.save(request);
          },
        });

        type({ name: 'Mine' });
        server.changeElsewhere({ name: 'Theirs' });
        await form.save();
        isBusy = true;

        expect(await form[choice]()).toBe('failed');
        expect(form.problem()?.code).toBe('keeps_changing');
        expect(form.question()?.conflicts).toMatchObject([{ mine: 'Mine', theirs: 'Theirs' }]);
        expect(form.values().name).toBe('Mine');

        isBusy = false;
        expect(await form[choice]()).toBe(outcome);
        expect(server.requests.at(-1)?.notUsed).toEqual({ name: notUsed });
        expect(server.record.values).toMatchObject({ name, notes: 'Theirs 5' });
      },
    );

    it('asks nothing when the other device now has the same value', async () => {
      const { form, server, type } = setup();

      type({ name: 'Mine' });
      server.changeElsewhere({ name: 'Theirs' });
      await form.save();
      server.changeElsewhere({ name: 'Mine' });

      expect(await form.useMine()).toBe('saved');
      expect(server.requests.at(-1)?.notUsed).toBeNull();
      expect(server.record.values.name).toBe('Mine');
    });

    it('asks when the same value on both sides changed there once more', async () => {
      let tries = 0;
      const { form, server, type } = setup({
        send: (request) => {
          tries += 1;
          server.changeElsewhere({ name: tries === 1 ? 'Mine' : 'Third' });

          return server.save(request);
        },
      });

      type({ name: 'Mine' });

      expect(await form.save()).toBe('asking');
      expect(form.question()?.conflicts).toMatchObject([
        { mine: 'Mine', theirs: 'Third', before: 'Split Ethernet sleeve' },
      ]);
    });

    it('asks when a field changed there between two saves of its own', async () => {
      let tries = 0;
      const { form, server, type } = setup({
        send: (request) => {
          tries += 1;
          server.changeElsewhere(tries === 1 ? { notes: 'Theirs' } : { name: 'Theirs' });

          return server.save(request);
        },
      });

      type({ name: 'Mine' });

      expect(await form.save()).toBe('asking');
      expect(server.requests).toHaveLength(2);
      expect(form.question()?.conflicts).toMatchObject([{ mine: 'Mine', theirs: 'Theirs' }]);
    });

    it('checks the combined values, shows the mistake and sends nothing', async () => {
      const { form, server, type } = setup({ rules: noNotesWithSleeve });

      type({ name: 'Sleeve' });
      server.changeElsewhere({ notes: 'Theirs' });

      expect(await form.save()).toBe('invalid');
      expect(server.requests).toHaveLength(1);
      expect(form.values()).toMatchObject({ name: 'Sleeve', notes: 'Theirs' });
      expect(form.mistakes()).toHaveLength(1);

      type({ notes: '' });
      expect(await form.save()).toBe('saved');
      expect(server.record.values).toMatchObject({ name: 'Sleeve', notes: '' });
    });

    it.each([
      { choice: 'useMine', mine: 'Sleeve', theirs: 'Theirs', outcome: 'saved' },
      { choice: 'useOther', mine: 'Mine', theirs: 'Sleeve', outcome: 'kept_other' },
    ] as const)(
      'still passes on the value not used after a mistake in what $choice combined',
      async ({ choice, mine, theirs, outcome }) => {
        const { form, server, type } = setup({ rules: noNotesWithSleeve });

        type({ name: mine });
        server.changeElsewhere({ name: theirs, notes: 'Theirs' });
        await form.save();

        // With "Use the other" the mistake is only in the values of the other device.
        expect(await form[choice]()).toBe('invalid');
        expect(server.requests).toHaveLength(1);
        expect(form.changed()).toBe(true);

        type({ notes: '' });
        expect(await form.save()).toBe(outcome);
        expect(server.record.values).toMatchObject({ name: 'Sleeve', notes: '' });
        expect(server.requests.at(-1)?.notUsed).toEqual({
          name: choice === 'useMine' ? theirs : mine,
        });
      },
    );

    it('decides per field what was not used when one of them is typed after a mistake', async () => {
      const { form, server, type } = setup({ rules: noNotesWithSleeve });

      type({ name: 'Mine', weight: '100.000' });
      server.changeElsewhere({ name: 'Sleeve', weight: '200.000', notes: 'Theirs' });
      await form.save();
      expect(await form.useOther()).toBe('invalid');

      type({ name: 'Own' });
      expect(await form.save()).toBe('saved');
      expect(server.record.values).toMatchObject({ name: 'Own', weight: '200.000' });
      expect(server.requests.at(-1)?.notUsed).toEqual({ name: 'Sleeve', weight: '100.000' });
    });

    it('shows the refusal and nothing else in a form that never combines', async () => {
      const readCurrent = vi.fn(() => NEVER);
      const { form, server, type } = setup({ neverCombines: true, readCurrent });

      type({ name: 'Mine' });
      server.changeElsewhere({ name: 'Theirs' });

      expect(await form.save()).toBe('failed');
      expect(form.problem()).toMatchObject({
        code: 'changed_elsewhere',
        detail: 'Reload and try again.',
      });
      expect(server.requests).toHaveLength(1);
      expect(readCurrent).not.toHaveBeenCalled();
      expect(form.values().name).toBe('Mine');

      form.refresh(server.record);
      expect(form.changedElsewhere()).toBeNull();
      expect(form.question()).toBeNull();
    });

    it('takes the question back when typing goes on', async () => {
      const { form, server, type } = setup();

      type({ name: 'Mine' });
      server.changeElsewhere({ name: 'Theirs' });
      await form.save();
      type({ name: 'Mine 2' });

      expect(form.question()).toBeNull();
      expect(form.values().name).toBe('Mine 2');
      expect(await form.save()).toBe('asking');
    });

    it('checks the form before "Use mine", like saving does', async () => {
      const { form, server, type } = setup();

      type({ name: '  ' });
      server.changeElsewhere({ name: 'Theirs' });
      form.refresh(server.record);
      form.showChangedElsewhere();
      expect(form.question()).not.toBeNull();

      const { attempts } = form;
      const attemptsBefore = attempts();

      expect(await form.useMine()).toBe('invalid');
      expect(server.requests).toHaveLength(0);
      expect(form.question()).toBeNull();
      expect(attempts()).toBeGreaterThan(attemptsBefore);
      expect(form.mistakes()).toHaveLength(1);
    });

    it('never sends unreadable grams as Unknown, whatever the answer is', async () => {
      // What a grams field reports for "abc": no value, and a mistake in the typed text.
      const { form, server, type } = setup({
        rules: (path) =>
          validate(path.weight, ({ value }) =>
            value() === null ? typedMistake('Use a number.', 'abc') : null,
          ),
      });

      type({ name: 'Mine', weight: null as never });
      server.changeElsewhere({ name: 'Theirs' });
      form.refresh(server.record);

      form.showChangedElsewhere();
      expect(form.question()?.conflicts.map(({ mine }) => mine)).not.toContain('Unknown');
      expect(await form.useMine()).toBe('invalid');

      form.showChangedElsewhere();
      expect(await form.useOther()).toBe('invalid');
      expect(server.requests).toHaveLength(0);
      expect(form.values().name).toBe('Mine');
    });

    it('quotes the text that can’t be read in the question about it', () => {
      const { form, server, type } = setup({
        rules: (path) =>
          validate(path.weight, ({ value }) =>
            value() === null ? typedMistake('Use a number.', '12,5,5') : null,
          ),
      });

      type({ weight: null as never });
      server.changeElsewhere({ weight: '300.000' });
      form.refresh(server.record);
      form.showChangedElsewhere();

      expect(form.question()?.conflicts[0].mine).toBe('“12,5,5”');
      expect(form.typedText()).toBe('Weight: “12,5,5”');
    });

    it('accepts "Use the other" when the mistake is in the value it replaces', async () => {
      const { form, server, type } = setup();

      type({ name: '', notes: 'Mine' });
      server.changeElsewhere({ name: 'Theirs' });
      form.refresh(server.record);
      form.showChangedElsewhere();

      expect(await form.useOther()).toBe('kept_other');
      expect(server.record.values).toMatchObject({ name: 'Theirs', notes: 'Mine' });
    });

    it('sends the name without the spaces around it after "Show"', async () => {
      const { form, server, type } = setup();

      type({ name: ' Mine ' });
      server.changeElsewhere({ name: 'Theirs' });
      form.refresh(server.record);
      form.showChangedElsewhere();
      await form.useMine();

      expect(server.record.values.name).toBe('Mine');
    });

    it.each(['useMine', 'useOther'] as const)(
      'takes the question back when the record is gone at %s',
      async (answer) => {
        let isGone = false;
        const { form, server, type } = setup({
          send: (request) =>
            isGone ? throwError(() => refused('not_found', 404)) : server.save(request),
        });

        type({ name: 'Mine', notes: 'Mine' });
        server.changeElsewhere({ name: 'Theirs' });
        form.refresh(server.record);
        form.showChangedElsewhere();
        isGone = true;

        expect(await form[answer]()).toBe('gone');
        expect(form.question()).toBeNull();
        expect(form.changedElsewhere()).toBeNull();
        expect(form.gone()).toBe(true);
      },
    );

    it('ignores what was read before the last save, or before a newer version', async () => {
      const { form, server, type } = setup();
      const beforeSave = server.record;

      type({ name: 'Mine' });
      await form.save();
      form.refresh(beforeSave);
      expect(form.values().name).toBe('Mine');

      type({ name: 'Mine again' });
      server.changeElsewhere({ name: 'Second' });

      const second = server.record;

      server.changeElsewhere({ name: 'Third' });
      form.refresh(server.record);
      form.refresh(second);
      expect(form.changedElsewhere()?.conflicts[0].theirs).toBe('Third');
    });

    it('takes over a refresh when only looking, and says it while editing', () => {
      const { form, server, type } = setup();

      server.changeElsewhere({ name: 'Second' });
      form.refresh(server.record);
      expect(form.values().name).toBe('Second');

      type({ name: 'Mine' });
      server.changeElsewhere({ notes: 'Theirs' });
      form.refresh(server.record);
      expect(form.changedElsewhere()).toBeNull();

      server.changeElsewhere({ name: 'Third' });
      form.refresh(server.record);
      expect(form.values().name).toBe('Mine');
      expect(form.changedElsewhere()?.conflicts[0].theirs).toBe('Third');

      form.showChangedElsewhere();
      expect(form.question()?.conflicts[0].theirs).toBe('Third');
    });
  });

  describe('while a sign-in is needed', () => {
    it('keeps a half-filled form without passwords, and gives it back once', () => {
      const { type, open } = setup();

      type({ name: 'Sleeve', password: 'typed by the owner' });
      expect(sessionStorage).toHaveLength(0);

      session.set('signed_out');
      TestBed.tick();
      expect(sessionStorage).toHaveLength(1);
      expect(JSON.stringify({ ...sessionStorage })).not.toContain('typed by the owner');

      session.set('signed_in');

      const reopened = open();

      expect(reopened.values()).toMatchObject({ name: 'Sleeve', password: '' });
      expect(reopened.changed()).toBe(true);
      expect(sessionStorage).toHaveLength(0);
    });

    it('drops what is typed in a form whose record is gone, when the owner signs out', async () => {
      const { form, type } = setup({ send: () => throwError(() => refused('not_found', 404)) });

      type({ name: 'Sleeve' });
      expect(await form.save()).toBe('gone');

      signOut();

      expect(sessionStorage).toHaveLength(0);
      expect(form.values().name).toBe('Split Ethernet sleeve');
    });

    it('drops the draft of a form that never opened again, when the owner signs out', () => {
      const { type } = setup();

      type({ name: 'Sleeve' });
      session.set('signed_out');
      TestBed.tick();
      TestBed.resetTestingModule();

      const saving = fakeSaving();

      session = saving.session;
      TestBed.configureTestingModule({ providers: saving.providers });
      setup({ id: 'another-form' });
      TestBed.tick();
      expect(sessionStorage).toHaveLength(1);

      signOut();
      expect(sessionStorage).toHaveLength(0);
    });

    it('keeps the answer whose save found a mistake, without passwords', async () => {
      const { form, server, type, open, leavePage } = setup({ rules: noNotesWithSleeve });

      type({ name: 'Mine', password: 'typed by the owner' });
      server.changeElsewhere({ name: 'Sleeve', notes: 'Theirs', password: 'from elsewhere' });
      await form.save();
      expect(await form.useOther()).toBe('invalid');

      session.set('signed_out');
      TestBed.tick();
      expect(JSON.stringify({ ...sessionStorage })).toContain('Mine');
      expect(JSON.stringify({ ...sessionStorage })).not.toContain('typed by the owner');
      expect(JSON.stringify({ ...sessionStorage })).not.toContain('from elsewhere');
      leavePage();
      session.set('signed_in');

      const again = open();

      expect(again.changed()).toBe(true);
      again.fields.notes().value.set('');
      expect(await again.save()).toBe('kept_other');
      expect(server.requests.at(-1)?.notUsed).toEqual({ name: 'Mine' });
    });

    it('keeps nothing of a form without changes', () => {
      setup();
      session.set('signed_out');
      TestBed.tick();

      expect(sessionStorage).toHaveLength(0);
    });

    it('still notices that the record changed meanwhile', () => {
      const { server, type, open } = setup();

      type({ name: 'Mine' });
      session.set('signed_out');
      TestBed.tick();
      server.changeElsewhere({ name: 'Theirs' });
      session.set('signed_in');

      expect(open().changedElsewhere()?.conflicts[0]).toMatchObject({
        mine: 'Mine',
        theirs: 'Theirs',
      });
    });
  });
});
