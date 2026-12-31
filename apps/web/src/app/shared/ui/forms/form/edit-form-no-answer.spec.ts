import {
  EnvironmentInjector,
  createEnvironmentInjector,
  runInInjectionContext,
} from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { NEVER, Observable, defer, of, throwError } from 'rxjs';

import { ApiProblem } from '../../../../core/api/problem';
import { PendingSaves } from '../../../../core/saves/pending-saves';
import { SaveOutcome } from '../../../../core/saves/save-outcomes';
import {
  NO_CONNECTION,
  apiProblem,
  fakeSaving,
  forgetKeptSaves,
  problemBody,
} from '../../../../core/saves/save-testing';
import { UnsavedChanges } from '../../surface';
import { EditForm, createEditForm } from './edit-form';
import { EditFormOptions, SaveRequest } from './edit-form-types';

interface Values {
  name: string;
  notes: string;
  password: string;
}

interface Spool {
  id: number;
  values: Values;
  version: number;
}

const EMPTY: Values = { name: '', notes: '', password: '' };

/** `lost`: stored, but the answer never comes. `silent`: still on its way. */
type Next = 'works' | 'lost' | 'never arrives' | 'silent' | ApiProblem;

/** Spools with keys and a look-up, as the API handles them. */
function createServer() {
  const answers = new Map<string, { body: string; spool: Spool }>();
  const closed = new Map<string, unknown>();

  const server = {
    spools: [] as Spool[],
    requests: [] as SaveRequest<Values>[],

    /** How the next tries go; after that everything works. */
    next: [] as Next[],

    send: (request: SaveRequest<Values>): Observable<Spool> =>
      defer(() => {
        const next = server.next.shift() ?? 'works';

        server.requests.push(request);

        if (next instanceof ApiProblem) {
          return throwError(() => next);
        }

        if (next === 'never arrives') {
          return throwError(() => NO_CONNECTION);
        }

        if (next === 'silent') {
          return NEVER;
        }

        const answer = server.store(request);

        return next === 'lost' ? throwError(() => NO_CONNECTION) : answer;
      }),

    store({ idempotencyKey, values, version }: SaveRequest<Values>): Observable<Spool> {
      const body = JSON.stringify([values, version]);
      const known = answers.get(idempotencyKey);

      if (closed.has(idempotencyKey)) {
        return throwError(() => apiProblem('request_closed'));
      }

      if (known) {
        return known.body === body
          ? of(known.spool)
          : throwError(() => apiProblem('idempotency_key_reused'));
      }

      const spool = { id: server.spools.length + 1, values, version: 1 };

      server.spools.push(spool);
      answers.set(idempotencyKey, { body, spool });

      return of(spool);
    },

    outcome(key: string): SaveOutcome {
      const known = answers.get(key);

      if (known) {
        return { state: 'done', result: { id: known.spool.id } };
      }

      closed.set(key, null);

      return { state: 'closed' };
    },
  };

  return server;
}

function setup(overrides: Partial<EditFormOptions<Values, Spool>> = {}) {
  const { lookUps, session, providers } = fakeSaving();
  const server = createServer();
  const events: string[] = [];

  TestBed.configureTestingModule({ providers });

  /** The server can be reached again, for look-ups. */
  const reach = async () => {
    vi.spyOn(lookUps, 'read').mockImplementation((key) => of(server.outcome(key)));
    await lookUp();
  };

  const lookUp = async () => {
    await TestBed.inject(PendingSaves).lookUpNow();
    await vi.advanceTimersByTimeAsync(0);
  };

  /** A form that can be closed, as when its drawer closes. */
  const open = (record = { values: EMPTY, version: null as number | null }) => {
    const injector = createEnvironmentInjector([], TestBed.inject(EnvironmentInjector));
    const form: EditForm<Values, Spool> = runInInjectionContext(injector, () =>
      createEditForm<Values, Spool>({
        id: 'add-spool',
        record,
        fields: {
          name: { label: 'Name', noun: 'the name' },
          notes: { label: 'Notes', noun: 'the notes', plural: true },
          password: { label: 'Password', noun: 'the password', secret: true },
        },
        send: server.send,
        readStored: () => defer(() => of(server.spools.at(-1)!)),
        onSaved: () => events.push('saved'),
        whenClosed: {
          name: ({ name }) => name,
          about: 'New spool',
          reopen: () => undefined,
          saved: ({ values }) => events.push(`${values.name} added`),
        },
        ...overrides,
      }),
    );

    return { form, close: () => injector.destroy() };
  };

  const type = (form: EditForm<Values, Spool>, values: Partial<Values>) => {
    Object.entries(values).forEach(([key, value]) => form.fields[key as 'name']().value.set(value));
    TestBed.tick();
  };

  return { server, lookUps, session, events, open, type, reach, lookUp };
}

describe('an edit form without an answer', () => {
  beforeEach(() => {
    sessionStorage.clear();
    vi.useFakeTimers();
  });

  afterEach(() => {
    forgetKeptSaves();
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it.each(['lost', apiProblem('internal_error', 500)] as const)(
    'finds one spool after the first try gave %s',
    async (next) => {
      const { server, events, open, type, reach } = setup();
      const { form } = open();

      type(form, { name: 'Black E' });
      server.next = [next];

      expect(await form.save()).toBe('no_answer');
      expect(form.noAnswer()).toBe(true);
      expect(form.problem()).toBeNull();

      if (next !== 'lost') {
        // Stored all the same, before the server broke.
        server.store(server.requests[0]);
      }

      await reach();

      expect(events).toEqual(['saved']);
      expect(form.noAnswer()).toBe(false);
      expect(server.spools).toHaveLength(1);
      expect(server.requests).toHaveLength(1);
    },
  );

  it.each([
    apiProblem('database_not_ready', 503),
    apiProblem('not_signed_in', 401),
    apiProblem('too_many_requests', 429),
    apiProblem('idempotency_key_reused'),
  ])('keeps key, lock and values when the second try gets $status $code', async (problem) => {
    const { server, events, open, type, reach } = setup();
    const { form } = open();

    type(form, { name: 'Black E' });
    server.next = ['lost', problem];
    await form.save();

    expect(await form.save()).toBe('no_answer');
    expect(form.noAnswer()).toBe(true);
    expect(form.problem()).toBeNull();
    expect(form.values().name).toBe('Black E');
    expect(server.requests[1].idempotencyKey).toBe(server.requests[0].idempotencyKey);

    await reach();
    expect(events).toEqual(['saved']);
    expect(server.spools).toHaveLength(1);
  });

  it('never sends other values with the same key, even if they changed under the lock', async () => {
    const { server, open, type } = setup();
    const { form } = open();

    type(form, { name: 'Black E' });
    server.next = ['lost'];
    await form.save();
    type(form, { name: 'Black F' });
    await form.save();

    expect(server.requests.map(({ values }) => values.name)).toEqual(['Black E', 'Black E']);
    expect(server.spools).toHaveLength(1);
  });

  it('works again when it never arrived, with a new key', async () => {
    const { server, open, type, reach } = setup();
    const { form } = open();

    type(form, { name: 'Black E' });
    server.next = ['never arrives'];
    await form.save();
    await reach();

    expect(form.noAnswer()).toBe(false);
    expect(form.problem()?.detail).toBe('Something went wrong.');
    expect(form.values().name).toBe('Black E');

    // The first try arrives after all, a minute later.
    server.store(server.requests[0]).subscribe({ error: () => undefined });

    expect(await form.save()).toBe('saved');
    expect(server.spools).toHaveLength(1);
    expect(server.requests[1].idempotencyKey).not.toBe(server.requests[0].idempotencyKey);
  });

  it('puts a mistake that the look-up found under its field', async () => {
    const { server, lookUps, open, type, lookUp } = setup();
    const { form } = open();

    type(form, { name: 'Black A' });
    server.next = ['never arrives'];
    await form.save();
    lookUps.answer = {
      state: 'refused',
      problem: problemBody('invalid_input', 422, 'x', [
        { field: 'name', message: 'You already have a Black A.' },
      ]),
    };
    await lookUp();

    expect(form.fields.name().errors()[0].message).toBe('You already have a Black A.');
    expect(form.lateMistakes()).toBe(1);
    expect(form.problem()).toBeNull();
  });

  it('gives a save whose key ended a new key, also with the same values', async () => {
    const { server, open, type } = setup();
    const { form } = open();

    type(form, { name: 'Black E' });
    server.next = [apiProblem('name_taken', 409, { isAboutKey: true })];

    expect(await form.save()).toBe('failed');
    expect(form.problem()?.code).toBe('name_taken');
    expect(await form.save()).toBe('saved');
    expect(server.requests[1].idempotencyKey).not.toBe(server.requests[0].idempotencyKey);
  });

  it('asks nothing on closing until it is known, and again after "isn’t saved"', async () => {
    const { server, open, type, reach } = setup();
    const { form } = open();
    const unsaved = TestBed.inject(UnsavedChanges);

    type(form, { name: 'Black E' });
    expect(unsaved.sentence()).not.toBeNull();

    server.next = ['never arrives'];
    await form.save();
    expect(unsaved.sentence()).toBeNull();

    await reach();
    expect(unsaved.sentence()).not.toBeNull();
  });

  describe('that closed', () => {
    it('ends in the normal message when it was saved', async () => {
      const { server, events, open, type, reach } = setup();
      const { form, close } = open();

      type(form, { name: 'Black E' });
      server.next = ['lost'];
      await form.save();
      close();
      await reach();

      expect(events).toEqual(['Black E added']);
      expect(server.spools).toHaveLength(1);
      expect(open().form.values().name).toBe('');
    });

    it('opens again with the same values and the reason, and counts as changed', async () => {
      const { server, open, type, reach } = setup();
      const { form, close } = open();

      type(form, { name: 'Black E', notes: 'From the shop' });
      server.next = ['never arrives'];
      await form.save();
      close();
      await reach();

      const pending = TestBed.inject(PendingSaves);

      expect(pending.unsaved()).toMatchObject([{ name: 'Black E', about: 'New spool' }]);

      const again = open().form;

      await vi.advanceTimersByTimeAsync(0);
      expect(pending.unsaved()).toHaveLength(0);
      expect(again.values()).toMatchObject({ name: 'Black E', notes: 'From the shop' });
      expect(again.problem()?.detail).toBe('Something went wrong.');
      expect(again.changed()).toBe(true);

      again.discard();
      expect(again.changed()).toBe(false);
    });

    it('goes on in a form that opens meanwhile: same values, same key, still locked', async () => {
      const { server, events, open, type, reach } = setup();
      const { form, close } = open();

      type(form, { name: 'Black E' });
      server.next = ['lost', NO_CONNECTION];
      await form.save();
      close();

      const again = open().form;

      expect(again.noAnswer()).toBe(true);
      expect(again.values().name).toBe('Black E');
      expect(await again.save()).toBe('no_answer');
      expect(server.requests[1].idempotencyKey).toBe(server.requests[0].idempotencyKey);

      await reach();
      expect(events).toEqual(['saved']);
      expect(server.spools).toHaveLength(1);
    });

    it('keeps no password, and then only looks up', async () => {
      const { server, open, type } = setup();
      const { form, close } = open();

      type(form, { name: 'Black E', password: 'typed by the owner' });
      server.next = ['never arrives'];
      await form.save();
      close();

      const again = open().form;

      expect(again.values()).toMatchObject({ name: 'Black E', password: '' });
      expect(await again.save()).toBe('no_answer');
      expect(server.requests).toHaveLength(1);
    });
  });

  describe('and the owner discards everything', () => {
    it('keeps nothing of it for after the sign-out', async () => {
      const { server, session, open, type } = setup();
      const { form } = open();

      type(form, { name: 'Black E' });
      server.next = ['never arrives'];
      await form.save();

      // As "Sign out anyway" does: the session is over before the forms are told.
      session.set('signed_out');
      TestBed.inject(PendingSaves).discardAll();
      TestBed.tick();

      expect(sessionStorage).toHaveLength(0);

      session.set('signed_in');
      expect(open().form.values().name).toBe('');
    });

    it.each([false, true])(
      'keeps nothing while a newer version is being read (form closed: %s)',
      async (isClosed) => {
        const { server, session, open, type } = setup({ readCurrent: () => NEVER });
        const { form, close } = open({ values: { ...EMPTY, name: 'Black E' }, version: 1 });

        type(form, { name: 'Black F' });
        server.next = [apiProblem('changed_elsewhere')];
        void form.save();
        await vi.advanceTimersByTimeAsync(0);

        session.set('signed_out');
        TestBed.inject(PendingSaves).discardAll();

        if (isClosed) {
          close();
        }

        TestBed.tick();
        expect(sessionStorage).toHaveLength(0);
        expect(TestBed.inject(PendingSaves).hasAny()).toBe(false);
      },
    );

    it('works again when the page stays, also during a second try', async () => {
      const { server, open, type } = setup();
      const { form } = open();

      type(form, { name: 'Black E' });
      server.next = ['never arrives', 'silent'];
      await form.save();

      const secondTry = form.save();

      TestBed.inject(PendingSaves).discardAll();
      TestBed.tick();
      expect(form.noAnswer()).toBe(false);
      expect(form.saving()).toBe(false);
      expect(form.changed()).toBe(false);

      await vi.advanceTimersByTimeAsync(15_000);
      expect(await secondTry).toBe('busy');
      expect(form.saving()).toBe(false);
    });
  });

  describe('and the session ends', () => {
    it('keeps the key with the draft when a first try needs the sign-in', async () => {
      const { server, session, open, type } = setup();
      const { form, close } = open();

      type(form, { name: 'Black E' });
      server.next = [apiProblem('not_signed_in', 401)];
      expect(await form.save()).toBe('failed');
      expect(form.noAnswer()).toBe(false);

      session.set('signed_out');
      TestBed.tick();
      close();
      session.set('signed_in');

      const again = open().form;

      await vi.advanceTimersByTimeAsync(0);

      expect(await again.save()).toBe('saved');
      expect(server.requests[1].idempotencyKey).toBe(server.requests[0].idempotencyKey);
    });

    it('gives other values another key after that sign-in', async () => {
      const { server, session, open, type } = setup();
      const { form, close } = open();

      type(form, { name: 'Black E' });
      server.next = [apiProblem('not_signed_in', 401)];
      await form.save();
      session.set('signed_out');
      TestBed.tick();
      close();
      session.set('signed_in');

      const again = open().form;

      await vi.advanceTimersByTimeAsync(0);

      type(again, { name: 'Black F' });
      await again.save();
      expect(server.requests[1].idempotencyKey).not.toBe(server.requests[0].idempotencyKey);
    });

    it('goes on with the same key after signing in again', async () => {
      const { server, session, events, open, type, reach } = setup();
      const { form, close } = open();

      type(form, { name: 'Black E' });
      server.next = ['lost', NO_CONNECTION];
      await form.save();
      session.set('signed_out');
      TestBed.tick();
      close();
      session.set('signed_in');

      const again = open().form;

      await vi.advanceTimersByTimeAsync(0);

      expect(again.noAnswer()).toBe(true);
      expect(await again.save()).toBe('no_answer');
      expect(server.requests[1].idempotencyKey).toBe(server.requests[0].idempotencyKey);

      await reach();
      expect(events).toContain('saved');
      expect(server.spools).toHaveLength(1);
    });
  });

  describe('of a record that changed on another device', () => {
    const record = { values: { ...EMPTY, name: 'Black E' }, version: 1 };
    const refusal: SaveOutcome = {
      state: 'refused',
      problem: problemBody('changed_elsewhere', 409, 'Reload and try again.'),
    };

    function onServer(values: Partial<Values>, version = 2) {
      return () =>
        of({
          values: { ...record.values, ...values },
          version,
          changedAt: '2026-01-15T17:14:00Z',
        });
    }

    it('asks the question once the look-up says so', async () => {
      const { server, lookUps, open, type, lookUp } = setup({
        readCurrent: onServer({ name: 'Theirs' }),
      });
      const { form } = open(record);

      type(form, { name: 'Mine' });
      server.next = ['never arrives'];
      await form.save();
      lookUps.answer = refusal;
      await lookUp();

      expect(form.question()?.conflicts).toMatchObject([{ mine: 'Mine', theirs: 'Theirs' }]);
      expect(form.noAnswer()).toBe(false);
    });

    it('asks it too in a form that was closed and opened again', async () => {
      const { server, lookUps, open, type, lookUp } = setup({
        readCurrent: onServer({ name: 'Theirs' }),
      });
      const { form, close } = open(record);

      type(form, { name: 'Mine' });
      server.next = ['never arrives'];
      await form.save();
      close();
      lookUps.answer = refusal;
      await lookUp();

      const again = open(record).form;

      await vi.advanceTimersByTimeAsync(0);
      expect(again.question()?.conflicts).toMatchObject([{ mine: 'Mine', theirs: 'Theirs' }]);
    });

    it.each([
      { choice: 'useMine', outcome: 'saved', notUsed: 'Theirs' },
      { choice: 'useOther', outcome: 'kept_other', notUsed: 'Mine' },
    ] as const)(
      'keeps the question when $choice got no answer and was refused while the form was closed',
      async ({ choice, outcome, notUsed }) => {
        let newest = onServer({ name: 'Theirs' });
        const { server, lookUps, open, type, lookUp } = setup({ readCurrent: () => newest() });
        const { form, close } = open(record);

        type(form, { name: 'Mine' });
        server.next = [apiProblem('changed_elsewhere'), 'never arrives'];
        await form.save();
        expect(await form[choice]()).toBe('no_answer');
        close();

        newest = onServer({ name: 'Theirs', notes: 'Newer' }, 3);
        lookUps.answer = refusal;
        await lookUp();

        const again = open(record).form;

        await vi.advanceTimersByTimeAsync(0);
        expect(server.requests).toHaveLength(2);
        expect(again.question()?.conflicts).toMatchObject([{ mine: 'Mine', theirs: 'Theirs' }]);
        expect(again.problem()).not.toBeNull();
        expect(again.values().name).toBe('Mine');

        expect(await again[choice]()).toBe(outcome);
        expect(server.requests[2]).toMatchObject({
          version: 3,
          values: { notes: 'Newer' },
          notUsed: { name: notUsed },
        });
      },
    );

    it('never passes on a password that was not used, and makes no key from it', async () => {
      const { server, open, type } = setup({ readCurrent: onServer({ password: '' }) });
      const start = { values: { ...record.values, password: 'before' }, version: 1 };
      const keys: string[] = [];

      for (const password of ['typed by the owner', 'another one']) {
        const { form } = open(start);

        vi.spyOn(crypto, 'getRandomValues').mockImplementation((bytes) => bytes);
        type(form, { password, notes: 'Mine' });
        server.next = [apiProblem('changed_elsewhere')];
        expect(await form.save()).toBe('asking');
        expect(await form.useOther()).toBe('kept_other');

        const request = server.requests.at(-1)!;

        expect(request.notUsed).toEqual({});
        expect(JSON.stringify(request)).not.toContain(password);
        keys.push(request.idempotencyKey);
      }

      expect(keys[0].split('.')[1]).toBe(keys[1].split('.')[1]);
    });

    it('never keeps a password that is in question', async () => {
      const { server, session, open, type } = setup({ readCurrent: onServer({ password: 'x1' }) });
      const { form } = open(record);

      type(form, { password: 'typed by the owner' });
      server.next = [apiProblem('changed_elsewhere'), 'never arrives'];
      await form.save();
      await form.useMine();
      session.set('signed_out');
      TestBed.tick();

      expect(sessionStorage).toHaveLength(1);
      expect(JSON.stringify({ ...sessionStorage })).not.toContain('typed by the owner');
      expect(JSON.stringify({ ...sessionStorage })).not.toContain('x1');
    });

    it('shows the normal "No answer" when its own second save gets none', async () => {
      const { server, open, type } = setup({ readCurrent: onServer({ notes: 'Theirs' }) });
      const { form } = open(record);

      type(form, { name: 'Mine' });
      server.next = [apiProblem('changed_elsewhere'), 'never arrives'];

      expect(await form.save()).toBe('no_answer');
      expect(form.noAnswer()).toBe(true);
      expect(form.problem()).toBeNull();
      expect(server.requests[1].idempotencyKey).not.toBe(server.requests[0].idempotencyKey);
    });

    it('shows the reason when its own second save is refused for another one', async () => {
      const { server, open, type } = setup({ readCurrent: onServer({ notes: 'Theirs' }) });
      const { form } = open(record);

      type(form, { name: 'Mine' });
      server.next = [apiProblem('changed_elsewhere'), apiProblem('disk_full', 507)];

      expect(await form.save()).toBe('failed');
      expect(form.problem()?.code).toBe('disk_full');
      expect(form.values()).toMatchObject({ name: 'Mine', notes: 'Theirs' });
    });

    it.each([
      { what: 'a field, form closed', isReload: false, isGroup: false },
      { what: 'a group, form closed', isReload: false, isGroup: true },
      { what: 'a field, page loaded again', isReload: true, isGroup: false },
      { what: 'a group, page loaded again', isReload: true, isGroup: true },
    ])(
      'still starts from the first version when it opens again ($what)',
      async ({ isReload, isGroup }) => {
        const newest = onServer(isGroup ? { notes: 'Theirs' } : { name: 'Theirs' });
        const overrides: Parameters<typeof setup>[0] = {
          readCurrent: newest,
          groups: isGroup ? [{ keys: ['name', 'notes'], label: 'Text', noun: 'the text' }] : [],
        };
        let page = setup(overrides);
        const { form, close } = page.open(record);

        page.type(form, { name: 'Mine' });
        page.server.next = ['never arrives'];
        await form.save();

        if (isReload) {
          page.session.set('signed_out');
          TestBed.tick();
          TestBed.resetTestingModule();
          page = setup(overrides);
        } else {
          close();
        }

        page.lookUps.answer = refusal;
        await page.lookUp();

        // The page has the newest record by now.
        const again = page.open({ values: { ...record.values, name: 'Theirs' }, version: 2 }).form;

        await vi.advanceTimersByTimeAsync(0);
        expect(again.values().name).toBe('Mine');
        again.dismissQuestion();

        const sentBefore = page.server.requests.length;

        page.server.next = [apiProblem('changed_elsewhere')];
        expect(await again.save()).toBe('asking');
        expect(again.question()?.conflicts).toHaveLength(1);
        expect(page.server.requests).toHaveLength(sentBefore + 1);
        expect(page.server.requests.at(-1)?.version).toBe(1);
        expect(page.server.spools).toHaveLength(0);
      },
    );

    it('combines other fields and saves again by itself, with a new key', async () => {
      const { server, lookUps, events, open, type, lookUp } = setup({
        readCurrent: onServer({ notes: 'Theirs' }),
      });
      const { form } = open(record);

      type(form, { name: 'Mine' });
      server.next = ['never arrives'];
      await form.save();
      lookUps.answer = refusal;
      await lookUp();

      expect(events).toEqual(['saved']);
      expect(form.problem()).toBeNull();
      expect(server.requests).toHaveLength(2);
      expect(server.requests[1]).toMatchObject({
        version: 2,
        values: { name: 'Mine', notes: 'Theirs' },
        changes: { name: 'Mine' },
      });
      expect(server.requests[1].idempotencyKey).not.toBe(server.requests[0].idempotencyKey);
    });

    it('moves to a mistake that this second save finds, though nobody waits for it', async () => {
      const { server, lookUps, open, type, lookUp } = setup({
        readCurrent: onServer({ notes: 'Theirs' }),
      });
      const { form } = open(record);

      type(form, { name: 'Mine' });
      server.next = [
        'never arrives',
        apiProblem('invalid_input', 422, { fieldErrors: [{ field: 'name', message: 'Taken.' }] }),
      ];
      await form.save();
      lookUps.answer = refusal;
      await lookUp();

      expect(form.fields.name().errors()[0].message).toBe('Taken.');
      expect(form.lateMistakes()).toBe(1);
    });

    it('sends nothing by itself when the refusal came while the form was closed', async () => {
      const { server, lookUps, open, type, lookUp } = setup({
        readCurrent: onServer({ notes: 'Theirs' }),
      });
      const { form, close } = open(record);

      type(form, { name: 'Mine' });
      server.next = ['never arrives'];
      await form.save();
      close();
      lookUps.answer = refusal;
      await lookUp();

      const again = open(record).form;

      await vi.advanceTimersByTimeAsync(0);
      expect(server.requests).toHaveLength(1);
      expect(again.values()).toMatchObject({ name: 'Mine', notes: 'Theirs' });
      // The form already starts from the newest version, so not the server's advice to reload.
      expect(again.problem()?.code).toBe('changed_once');

      expect(await again.save()).toBe('saved');
      expect(server.requests[1]).toMatchObject({ version: 2, changes: { name: 'Mine' } });
    });

    it('sends nothing by itself without the password that was not kept', async () => {
      const { server, lookUps, open, type, lookUp } = setup({
        readCurrent: onServer({ notes: 'Theirs' }),
      });
      const { form, close } = open(record);

      type(form, { name: 'Mine', password: 'typed by the owner' });
      server.next = ['never arrives'];
      await form.save();
      close();

      const again = open(record).form;

      lookUps.answer = refusal;
      await lookUp();

      expect(server.requests).toHaveLength(1);
      expect(again.problem()?.code).toBe('changed_once');
    });
  });
});
