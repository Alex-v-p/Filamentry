import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { validate } from '@angular/forms/signals';
import { EMPTY, NEVER, Observable, of, throwError } from 'rxjs';

import { ApiProblem } from '../../../../core/api/problem';
import { SessionStore } from '../../../../core/auth/session-store';
import { typedMistake } from '../fields/field-base';
import { sameGrams } from '../values/grams-text';
import { nameRule } from '../values/text-rules';
import { createEditForm } from './edit-form';
import { CurrentRecord, EditFormOptions, SaveRequest } from './edit-form-types';
import { UnsavedChanges } from './unsaved-changes';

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

const NO_ANSWER = new ApiProblem({
  kind: 'unreachable',
  status: 0,
  code: 'unreachable',
  detail: '',
});

function refused(
  code: string,
  status = 409,
  fieldErrors: { field: string; message: string }[] = [],
) {
  return new ApiProblem({ kind: 'problem', status, code, detail: 'Not possible.', fieldErrors });
}

const session = { state: signal('signed_in') };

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

function setup(overrides: Partial<EditFormOptions<Values, Server>> = {}) {
  const server = createServer();
  const events: string[] = [];
  const open = (record: Server = server.record) =>
    TestBed.runInInjectionContext(() =>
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
        onSaved: () => events.push('saved'),
        onKeptOther: () => events.push('kept other'),
        ...overrides,
      }),
    );
  const form = open();

  return {
    server,
    events,
    form,
    open,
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
    session.state.set('signed_in');
    TestBed.configureTestingModule({ providers: [{ provide: SessionStore, useValue: session }] });
  });

  afterEach(() => vi.useRealTimers());

  describe('changed', () => {
    it('compares with the loaded values, so putting the old one back is no change', () => {
      const { form, type } = setup();
      const unsaved = TestBed.inject(UnsavedChanges);

      type({ name: 'Sleeve', weight: '356.00' });
      expect(unsaved.any()).toBe(true);
      expect(unsaved.sentence()).toBe('You changed the name and the weight of Black E.');

      type({ name: 'Split Ethernet sleeve', weight: '359.00' });
      expect(form.changed()).toBe(false);
      expect(unsaved.any()).toBe(false);
    });

    it('is over after discarding', () => {
      const { form, type } = setup();

      type({ name: 'Sleeve' });
      TestBed.inject(UnsavedChanges).discardAll();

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

    it('gives up after 15 s, keeps everything and tries again with the same key', async () => {
      vi.useFakeTimers();

      const keys: string[] = [];
      const { form, type } = setup({
        send: ({ idempotencyKey }) => {
          keys.push(idempotencyKey);
          return NEVER;
        },
      });

      type({ name: 'Sleeve' });

      const first = form.save();

      TestBed.tick();
      await vi.advanceTimersByTimeAsync(10_000);
      expect(form.slow()).toBe(true);

      await vi.advanceTimersByTimeAsync(5000);
      expect(await first).toBe('failed');
      expect(form.problem()?.isConnectionProblem).toBe(true);
      expect(form.values().name).toBe('Sleeve');
      expect(form.changed()).toBe(true);

      void form.save();
      await vi.advanceTimersByTimeAsync(0);
      expect(keys[1]).toBe(keys[0]);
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

    it('sends nothing for "Use the other" when nothing else changed', async () => {
      const { form, server, type } = setup();

      type({ name: 'Mine' });
      server.changeElsewhere({ name: 'Theirs' });
      await form.save();
      await form.useOther();

      expect(server.requests).toHaveLength(1);
      expect(form.changed()).toBe(false);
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

    it('does not take its own save without an answer for one of another device', async () => {
      let losesAnswer = true;
      const server = createServer();
      const { form, type } = setup({
        send: (request) => {
          const answer = server.save(request);

          if (losesAnswer) {
            losesAnswer = false;
            answer.subscribe();
            return throwError(() => NO_ANSWER);
          }

          return answer;
        },
        readCurrent: () => of(server.record),
      });

      type({ name: 'First' });
      expect(await form.save()).toBe('failed');
      type({ name: 'Second' });

      expect(await form.save()).toBe('saved');
      expect(server.record.values.name).toBe('Second');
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
          validate(path.weight, ({ value }) => (value() === null ? typedMistake('abc') : null)),
      });

      type({ name: 'Mine', weight: null as never });
      server.changeElsewhere({ name: 'Theirs' });
      form.refresh(server.record);

      form.showChangedElsewhere();
      expect(await form.useMine()).toBe('invalid');

      form.showChangedElsewhere();
      expect(await form.useOther()).toBe('invalid');
      expect(server.requests).toHaveLength(0);
      expect(form.values().name).toBe('Mine');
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

      session.state.set('signed_out');
      TestBed.tick();
      expect(sessionStorage).toHaveLength(1);
      expect(JSON.stringify({ ...sessionStorage })).not.toContain('typed by the owner');

      session.state.set('signed_in');

      const reopened = open();

      expect(reopened.values()).toMatchObject({ name: 'Sleeve', password: '' });
      expect(reopened.changed()).toBe(true);
      expect(sessionStorage).toHaveLength(0);
    });

    it('keeps nothing of a form without changes', () => {
      setup();
      session.state.set('signed_out');
      TestBed.tick();

      expect(sessionStorage).toHaveLength(0);
    });

    it('still notices that the record changed meanwhile', () => {
      const { server, type, open } = setup();

      type({ name: 'Mine' });
      session.state.set('signed_out');
      TestBed.tick();
      server.changeElsewhere({ name: 'Theirs' });
      session.state.set('signed_in');

      expect(open().changedElsewhere()?.conflicts[0]).toMatchObject({
        mine: 'Mine',
        theirs: 'Theirs',
      });
    });
  });

  it('treats an answer without content as a failure to read, not as saved', async () => {
    const { form, type } = setup({ send: () => EMPTY });

    type({ name: 'Sleeve' });

    expect(await form.save()).toBe('failed');
    expect(form.values().name).toBe('Sleeve');
  });
});
