import {
  Component,
  EnvironmentInjector,
  createEnvironmentInjector,
  runInInjectionContext,
  signal,
} from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { FormField } from '@angular/forms/signals';
import { Router } from '@angular/router';
import { NEVER, Observable, defer, of, throwError } from 'rxjs';

import { ApiProblem } from '../../../../core/api/problem';
import type { SessionState } from '../../../../core/auth/session-store';
import { SessionStore } from '../../../../core/auth/session-store';
import { PendingSaves } from '../../../../core/saves/pending-saves';
import { SaveOutcome, SaveOutcomes } from '../../../../core/saves/save-outcomes';
import { NO_CONNECTION, apiProblem, forgetKeptSaves } from '../../../../core/saves/save-testing';
import { UnsavedChanges } from '../../surface';
import { Toasts } from '../../toast/toasts';
import { TextField } from '../fields/text-field';
import { EditForm, createEditForm } from './edit-form';
import { EditFormOptions, SaveRequest } from './edit-form-types';

interface Values {
  name: string;
  password: string;
  photo: File | null;
}

const EMPTY: Values = { name: '', password: '', photo: null };

const PHOTO = new File(['synthetic'], 'spool.jpg');

/** `lost`: stored, but the answer never comes. `silent`: still on its way. */
type Next = 'works' | 'lost' | 'never arrives' | 'silent' | ApiProblem;

/** Keeps every key for good, as the API does. It outlives the page. */
function createServer() {
  const stored = new Map<string, { body: string; values: Values }>();
  const closed = new Set<string>();

  const server = {
    requests: [] as SaveRequest<Values>[],
    lookedUp: [] as string[],
    next: [] as Next[],
    canBeReached: true,
    spools: () => [...stored.values()].map(({ values }) => values.name),

    send: (request: SaveRequest<Values>): Observable<Values> =>
      defer(() => {
        const next = server.next.shift() ?? 'works';

        server.requests.push(request);

        if (next instanceof ApiProblem) {
          return throwError(() => next);
        }

        if (next === 'silent') {
          return NEVER;
        }

        const answer = next === 'never arrives' ? null : server.store(request);

        return next === 'works' && answer ? answer : throwError(() => NO_CONNECTION);
      }),

    store({ idempotencyKey: key, values }: SaveRequest<Values>): Observable<Values> {
      const body = JSON.stringify(values);
      const known = stored.get(key);

      if (closed.has(key)) {
        return throwError(() => apiProblem('request_closed', 409, { isAboutKey: true }));
      }

      if (known && known.body !== body) {
        return throwError(() => apiProblem('idempotency_key_reused'));
      }

      stored.set(key, { body, values });

      return of(values);
    },

    outcome(key: string): Observable<SaveOutcome> {
      server.lookedUp.push(key);

      if (!server.canBeReached) {
        return throwError(() => NO_CONNECTION);
      }

      if (stored.has(key)) {
        return of<SaveOutcome>({ state: 'done', result: {} });
      }

      closed.add(key);

      return of<SaveOutcome>({ state: 'closed' });
    },
  };

  return server;
}

function browserStorage(): Record<string, string> {
  return { ...sessionStorage };
}

const typedValuesInBrowser = () =>
  Object.keys(sessionStorage).filter((key) => key.startsWith('filamentry.'));

/** One tab, before and after a reload, with a server that stays the same. */
function createTab(server = createServer()) {
  const tab = {
    server,
    session: signal<SessionState>('signed_in'),
    toasts: {
      noAnswer: vi.fn(() => 7),
      success: vi.fn(),
      error: vi.fn(),
      close: vi.fn(),
      setUnsaved: vi.fn(),
    },
    pending: () => TestBed.inject(PendingSaves),

    /** The page loads, with what the browser kept for this tab. */
    async load(state: SessionState = 'signed_in', kept = browserStorage()): Promise<void> {
      // A page that goes doesn't get to clean up, unlike a component.
      TestBed.resetTestingModule();
      sessionStorage.clear();
      Object.entries(kept).forEach(([key, value]) => sessionStorage.setItem(key, value));

      tab.session = signal(state);
      Object.values(tab.toasts).forEach((toast) => toast.mockClear());
      TestBed.configureTestingModule({
        providers: [
          { provide: SaveOutcomes, useValue: { read: (key: string) => server.outcome(key) } },
          { provide: SessionStore, useValue: { state: tab.session } },
          { provide: Toasts, useValue: tab.toasts },
        ],
      });
      // As the app does at the start.
      TestBed.inject(PendingSaves);
      await tab.settle();
    },

    async settle(): Promise<void> {
      TestBed.tick();
      await vi.advanceTimersByTimeAsync(0);
      TestBed.tick();
    },

    open(overrides: Partial<EditFormOptions<Values, Values>> = {}) {
      const injector = createEnvironmentInjector([], TestBed.inject(EnvironmentInjector));
      const form: EditForm<Values, Values> = runInInjectionContext(injector, () =>
        createEditForm<Values, Values>({
          id: 'add-spool',
          record: { values: EMPTY, version: null },
          fields: {
            name: { label: 'Name', noun: 'the name' },
            password: { label: 'Password', noun: 'the password', secret: true },
            photo: { label: 'Photo', noun: 'the photo' },
          },
          send: server.send,
          readStored: () => of(EMPTY),
          whenClosed: {
            name: ({ name }) => name,
            about: 'New spool',
            doing: ({ name }) => `adding ${name}`,
            savedText: ({ name }) => `${name} added`,
            address: '/spools/new',
            reopen: () => undefined,
            saved: () => undefined,
          },
          ...overrides,
        }),
      );

      return { form, close: () => injector.destroy() };
    },

    type(form: EditForm<Values, Values>, values: Partial<Values>): void {
      form.fields().value.update((typed) => ({ ...typed, ...values }));
      TestBed.tick();
    },

    /** Black E is sent, and this happens to it. */
    async send(next: Next, values: Partial<Values> = { name: 'Black E' }, overrides = {}) {
      const { form, close } = tab.open(overrides);

      tab.type(form, values);
      server.next = [next];
      server.canBeReached = false;
      void form.save();
      await tab.settle();
      server.canBeReached = true;

      return { form, close };
    },
  };

  return tab;
}

describe('a form over a reload', () => {
  beforeEach(() => {
    sessionStorage.clear();
    localStorage.clear();
    vi.useFakeTimers();
  });

  afterEach(() => {
    forgetKeptSaves();
    localStorage.clear();
    vi.useRealTimers();
  });

  describe('with a save without an answer', () => {
    it.each([
      { next: 'lost', isClosed: true },
      { next: 'lost', isClosed: false },
      { next: 'silent', isClosed: false },
    ] as const)(
      'looks the same key up and says how it ended ($next, form closed: $isClosed)',
      async ({ next, isClosed }) => {
        const tab = createTab();

        await tab.load();

        const { close } = await tab.send(next);
        const key = tab.server.requests[0].idempotencyKey;

        if (next === 'silent') {
          tab.server.store(tab.server.requests[0]);
        }

        if (isClosed) {
          close();
        }

        tab.server.canBeReached = false;
        await tab.load();
        expect(tab.toasts.noAnswer).toHaveBeenCalledWith(
          'No answer about adding Black E. It may have worked.',
          expect.anything(),
        );

        tab.server.canBeReached = true;
        await tab.pending().lookUpNow();
        await tab.settle();
        expect(new Set(tab.server.lookedUp)).toEqual(new Set([key]));
        expect(tab.toasts.success).toHaveBeenCalledWith('Black E added', { inPlaceOf: 7 });
        expect(tab.server.spools()).toEqual(['Black E']);
        expect(typedValuesInBrowser()).toEqual([]);
      },
    );

    it('shows the kept values locked when its form opens, and tries again with the same key', async () => {
      const tab = createTab();

      await tab.load();
      await tab.send('never arrives');
      tab.server.canBeReached = false;
      await tab.load();

      const { form } = tab.open();

      expect(form.values().name).toBe('Black E');
      expect(form.noAnswer()).toBe(true);
      expect(tab.toasts.close).toHaveBeenCalledWith(7);

      expect(await form.save()).toBe('saved');
      expect(tab.server.requests[1].idempotencyKey).toBe(tab.server.requests[0].idempotencyKey);
      expect(tab.server.spools()).toEqual(['Black E']);
      await tab.settle();
      expect(typedValuesInBrowser()).toEqual([]);
    });

    it('offers to open it again at its address when it never arrived, after every reload', async () => {
      const tab = createTab();

      await tab.load();
      await tab.send('never arrives');
      await tab.load();
      expect(tab.pending().unsaved()).toMatchObject([{ name: 'Black E', about: 'New spool' }]);

      await tab.load();

      const navigate = vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);

      tab.pending().unsaved()[0].reopen();
      expect(navigate).toHaveBeenCalledWith('/spools/new');

      const { form } = tab.open();

      await tab.settle();
      expect(form.values().name).toBe('Black E');
      expect(form.problem()?.detail).toBe('Something went wrong.');
      expect(await form.save()).toBe('saved');
      expect(tab.server.spools()).toEqual(['Black E']);
    });
  });

  describe('with a save that was refused', () => {
    const diskFull = apiProblem('disk_full', 507);

    it('keeps it with the reason, also with what was typed since', async () => {
      const tab = createTab();

      await tab.load();

      const { form } = await tab.send(diskFull);

      tab.type(form, { name: 'Black F' });
      await tab.load();
      expect(tab.pending().unsaved()).toMatchObject([{ name: 'Black F' }]);

      const again = tab.open().form;

      await tab.settle();
      expect(again.values().name).toBe('Black F');
      expect(again.problem()?.code).toBe('disk_full');
    });

    it.each(['discards it', 'saves it', 'puts the old value back'])(
      'keeps nothing once the owner %s',
      async (what) => {
        const tab = createTab();

        await tab.load();

        const { form, close } = await tab.send(diskFull);

        expect(typedValuesInBrowser()).toHaveLength(1);

        if (what === 'discards it') {
          form.discard();
        } else if (what === 'saves it') {
          await form.save();
          // A drawer closes at once, before anything else happens.
          close();
        } else {
          tab.type(form, { name: '' });
        }

        await tab.settle();
        expect(typedValuesInBrowser()).toEqual([]);
      },
    );

    it('keeps nothing after "Discard changes" on the toast', async () => {
      const tab = createTab();

      await tab.load();
      await tab.send(diskFull);
      await tab.load();
      tab.pending().discardUnsaved(tab.pending().unsaved());

      expect(typedValuesInBrowser()).toEqual([]);
    });
  });

  describe('with values that were never sent', () => {
    it('drops them at a reload', async () => {
      const tab = createTab();

      await tab.load();
      tab.type(tab.open().form, { name: 'Black E' });
      await tab.load();

      expect(tab.open().form.values().name).toBe('');
      expect(tab.pending().hasAny()).toBe(false);
    });

    it('keeps them when the session expired, also over a reload of the sign-in page', async () => {
      const tab = createTab();

      await tab.load();

      const { form, close } = tab.open();

      tab.type(form, { name: 'Black E' });
      tab.session.set('signed_out');
      TestBed.tick();
      close();
      await tab.load('signed_out');
      tab.session.set('signed_in');
      await tab.settle();

      expect(tab.open().form.values().name).toBe('Black E');
    });
  });

  it('forgets drafts 60 s after signing in, but never a save that is not settled', async () => {
    const tab = createTab();

    await tab.load();

    const draft = tab.open({ id: 'never-sent' });
    const sent = await tab.send(apiProblem('not_signed_in', 401));

    tab.type(draft.form, { name: 'Black F' });
    tab.session.set('signed_out');
    TestBed.tick();
    draft.close();
    sent.close();
    expect(typedValuesInBrowser()).toHaveLength(2);

    tab.session.set('signed_in');
    TestBed.tick();
    await vi.advanceTimersByTimeAsync(61_000);
    expect(tab.open({ id: 'never-sent' }).form.values().name).toBe('');
    expect(tab.pending().unsaved()).toMatchObject([{ name: 'Black E' }]);

    await tab.load();

    const { form } = tab.open();

    await tab.settle();
    expect(form.values().name).toBe('Black E');
    expect(form.problem()).toBeNull();
    expect(await form.save()).toBe('saved');
    expect(tab.server.requests[1].idempotencyKey).toBe(tab.server.requests[0].idempotencyKey);
  });

  describe('in a tab that is restored or copied', () => {
    it('shows nothing and asks nothing before the owner is signed in', async () => {
      const tab = createTab();

      await tab.load();
      await tab.send('lost');

      const lookedUpBefore = tab.server.lookedUp.length;

      await tab.load('signed_out');

      const { form } = tab.open();

      expect(form.values().name).toBe('');
      expect(tab.pending().hasAny()).toBe(false);
      expect(tab.toasts.noAnswer).not.toHaveBeenCalled();
      expect(tab.server.lookedUp).toHaveLength(lookedUpBefore);

      // The page was already open, for example because the server couldn't be reached.
      tab.server.canBeReached = false;
      tab.session.set('signed_in');
      await tab.settle();
      expect(form.values().name).toBe('Black E');
      expect(form.noAnswer()).toBe(true);
    });

    it('keeps nothing when the owner signed out here', async () => {
      const tab = createTab();

      await tab.load();
      await tab.send('lost');
      tab.session.set('signed_out');
      TestBed.inject(UnsavedChanges).discardAll();
      tab.pending().discardAll();
      await tab.settle();

      expect(typedValuesInBrowser()).toEqual([]);
    });

    it('removes everything when it opens after the owner signed out in another tab', async () => {
      const tab = createTab();

      await tab.load();
      await tab.send('lost');

      const copy = browserStorage();

      tab.pending().discardAll();
      await tab.load('signed_in', copy);

      expect(typedValuesInBrowser()).toEqual([]);
      expect(tab.pending().hasAny()).toBe(false);
      expect(tab.open().form.values().name).toBe('');
    });

    it('lets go at the next sign-in when it was open while the owner signed out elsewhere', async () => {
      const tab = createTab();

      await tab.load();

      const sent = await tab.send('lost');
      const draft = tab.open({ id: 'never-sent' });

      tab.server.canBeReached = false;
      tab.type(draft.form, { name: 'Black F' });
      localStorage.setItem('filamentry.last-sign-out', 'another tab');
      tab.session.set('signed_out');
      TestBed.tick();
      sent.close();
      draft.close();
      tab.session.set('signed_in');
      await tab.settle();

      expect(tab.pending().hasAny()).toBe(false);
      expect(tab.open({ id: 'never-sent' }).form.values().name).toBe('');
      expect(typedValuesInBrowser()).toEqual([]);

      // From here on it keeps again.
      await tab.send('never arrives');
      await tab.load();
      expect(tab.pending().unsaved()).toHaveLength(1);
    });

    it('stores one thing when both tabs try again, and both hear that it worked', async () => {
      const tab = createTab();

      await tab.load();
      await tab.send('never arrives');

      const copy = browserStorage();

      for (const kept of [browserStorage(), copy]) {
        await tab.load('signed_in', kept);

        const { form } = tab.open();

        await tab.settle();
        expect(form.problem()).not.toBeNull();
        expect(await form.save()).toBe('saved');
      }

      expect(tab.server.spools()).toEqual(['Black E']);
      expect(new Set(tab.server.requests.map((request) => request.idempotencyKey)).size).toBe(2);
    });

    it('stores one thing when the server was too busy for one of the tabs', async () => {
      const tab = createTab();

      await tab.load();
      await tab.send('never arrives');

      const copy = browserStorage();

      await tab.load('signed_in', browserStorage());

      const first = tab.open().form;

      await tab.settle();
      tab.server.next = [apiProblem('disk_full', 507), apiProblem('too_many_requests', 429)];
      expect(await first.save()).toBe('failed');
      expect(await first.save()).toBe('failed');
      expect(await first.save()).toBe('saved');

      await tab.load('signed_in', copy);

      const second = tab.open().form;

      await tab.settle();
      expect(await second.save()).toBe('saved');
      expect(tab.server.spools()).toEqual(['Black E']);
    });

    it('stores one thing when both tabs send a draft from before the sign-in', async () => {
      const tab = createTab();

      await tab.load();

      const { form, close } = tab.open();

      tab.type(form, { name: 'Black E' });
      tab.session.set('signed_out');
      TestBed.tick();
      close();

      const copy = browserStorage();

      for (const kept of [copy, copy]) {
        await tab.load('signed_in', kept);
        expect(await tab.open().form.save()).toBe('saved');
      }

      expect(tab.server.spools()).toEqual(['Black E']);
    });

    it.each(['never arrives', apiProblem('internal_error', 500)] as const)(
      'never says that other values were saved, after %s and a reload',
      async (next) => {
        const tab = createTab();

        await tab.load();
        await tab.send('never arrives');

        const copy = browserStorage();

        await tab.load('signed_in', browserStorage());

        const first = tab.open().form;

        await tab.settle();
        await first.save();
        expect(tab.server.spools()).toEqual(['Black E']);

        await tab.load('signed_in', copy);

        const second = tab.open().form;

        await tab.settle();
        tab.type(second, { name: 'Black F' });
        tab.server.next = [next];
        tab.server.canBeReached = false;
        expect(await second.save()).toBe('no_answer');
        tab.server.canBeReached = true;
        await tab.load();

        expect(tab.toasts.success).not.toHaveBeenCalled();
        expect(tab.pending().unsaved()).toMatchObject([{ name: 'Black F' }]);

        const { form } = tab.open();

        await tab.settle();
        expect(await form.save()).toBe('saved');
        expect(tab.server.spools()).toEqual(['Black E', 'Black F']);
      },
    );

    it('stores one thing when the page stayed open over the sign-in and its copy saves too', async () => {
      const tab = createTab();

      await tab.load();

      const { form } = tab.open();

      tab.type(form, { name: 'Black E' });
      tab.session.set('signed_out');
      TestBed.tick();

      const copy = browserStorage();

      tab.session.set('signed_in');
      TestBed.tick();
      expect(await form.save()).toBe('saved');

      await tab.load('signed_in', copy);
      expect(await tab.open().form.save()).toBe('saved');
      expect(tab.server.spools()).toEqual(['Black E']);
    });

    it('lets go when it slept through a sign-out and a sign-in elsewhere', async () => {
      const tab = createTab();

      await tab.load();
      await tab.send('never arrives');
      localStorage.setItem('filamentry.last-sign-out', 'another tab');
      document.dispatchEvent(new Event('visibilitychange'));
      await tab.settle();

      expect(tab.pending().hasAny()).toBe(false);
      expect(typedValuesInBrowser()).toEqual([]);

      await tab.send(apiProblem('disk_full', 507), { name: 'Black F' });
      await tab.load();
      expect(tab.pending().unsaved()).toMatchObject([{ name: 'Black F' }]);
    });
  });

  describe('with text in the browser that is damaged or from an older version', () => {
    type Damage = (text: string) => string;

    const changeJson =
      (change: (stamped: { format?: number; value: never }) => void): Damage =>
      (text) => {
        const stamped = JSON.parse(text);

        change(stamped);

        return JSON.stringify(stamped);
      };

    const damages: [string, Damage][] = [
      ['cut off', (text) => text.slice(0, -20)],
      ['another format', changeJson((stamped) => delete stamped.format)],
      ['nothing in it', changeJson((stamped) => (stamped.value = {} as never))],
      [
        'no draft',
        changeJson(({ value }) => {
          delete (value as { contents: { draft?: unknown } }).contents?.draft;
          delete (value as { values?: unknown }).values;
        }),
      ],
      [
        'a value of another kind',
        (text) => text.replaceAll('"name":"Black E"', '"name":{"first":"Black E"}'),
      ],
    ];

    it.each(damages)('opens the form anew: a save, %s', async (_, damage) => {
      const tab = createTab();

      await tab.load();
      await tab.send(apiProblem('disk_full', 507));

      const kept = browserStorage();

      await tab.load('signed_in', damaged(kept, damage));

      const { form } = tab.open();

      await tab.settle();
      expect(form.values()).toEqual(EMPTY);
      expect(typedValuesInBrowser()).toEqual([]);
      tab.type(form, { name: 'Black F' });
      expect(await form.save()).toBe('saved');
    });

    it.each(damages)('opens the form anew: a draft, %s', async (_, damage) => {
      const tab = createTab();

      await tab.load();

      const { form, close } = tab.open();

      tab.type(form, { name: 'Black E' });
      tab.session.set('signed_out');
      TestBed.tick();
      close();
      await tab.load('signed_in', damaged(browserStorage(), damage));

      expect(tab.open().form.values()).toEqual(EMPTY);
      expect(typedValuesInBrowser()).toEqual([]);
    });

    function damaged(kept: Record<string, string>, damage: Damage) {
      return Object.fromEntries(Object.entries(kept).map(([key, text]) => [key, damage(text)]));
    }

    it('judges nothing that a form of this page left behind', async () => {
      const tab = createTab();
      // A value that can be a text or an object.
      const start = { ...EMPTY, photo: 'none' as never };
      const overrides = { record: { values: start, version: null } };

      await tab.load();

      const { close } = await tab.send('never arrives', { name: 'Black E' }, overrides);

      close();

      const again = tab.open(overrides);

      expect(again.form.values().name).toBe('Black E');
      again.close();
      expect(
        tab
          .open({ record: { values: { ...EMPTY, name: 5 as never }, version: null } })
          .form.values().name,
      ).toBe('Black E');
    });

    it('removes the older text when a newer one can’t be written', async () => {
      const tab = createTab();

      await tab.load();

      const { form } = await tab.send(apiProblem('disk_full', 507));

      expect(typedValuesInBrowser()).toHaveLength(1);

      const write = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
        throw new DOMException('Full', 'QuotaExceededError');
      });

      tab.type(form, { name: 'Black F' });
      write.mockRestore();

      expect(typedValuesInBrowser()).toEqual([]);
    });
  });

  describe('without what is never kept', () => {
    it.each([
      { what: 'photo', values: { photo: PHOTO }, note: 'Choose the photo again' },
      { what: 'password', values: { password: 'typed' }, note: 'Type the password again' },
    ])('only looks up a save with a $what and says what to do', async ({ what, values, note }) => {
      const tab = createTab();

      await tab.load();
      await tab.send('never arrives', { name: 'Black E', ...values });
      expect(JSON.stringify(browserStorage())).toContain('Black E');
      expect(JSON.stringify(browserStorage())).not.toMatch(/typed|spool\.jpg/);

      tab.server.canBeReached = false;
      await tab.load();

      const { form } = tab.open();

      expect(form.values()).toEqual({ ...EMPTY, name: 'Black E' });
      expect(await form.save()).toBe('no_answer');
      expect(tab.server.requests).toHaveLength(1);

      tab.server.canBeReached = true;
      await tab.pending().lookUpNow();
      await tab.settle();
      expect(form.problem()).not.toBeNull();
      expect(form.fillInAgain()).toBe(note);

      tab.type(form, { [what]: Object.values(values)[0] });
      expect(form.fillInAgain()).toBeNull();
      expect(await form.save()).toBe('saved');
      expect(tab.server.spools()).toEqual(['Black E']);
    });

    it.each([
      { type: 'password', autocomplete: 'off' },
      { type: 'text', autocomplete: 'new-password' },
      { type: 'text', autocomplete: 'one-time-code' },
    ] as const)(
      'knows by the input that a field is secret ($type, $autocomplete)',
      async (input) => {
        const tab = createTab();

        await tab.load();
        SecretHost.input = input;

        const fixture = TestBed.createComponent(SecretHost);
        const { form } = fixture.componentInstance;

        fixture.detectChanges();
        await tab.settle();
        form.fields.code().value.set('synthetic secret');
        form.fields.name().value.set('Black E');
        tab.server.canBeReached = false;
        await form.save();
        await tab.settle();

        expect(JSON.stringify(browserStorage())).toContain('Black E');
        expect(JSON.stringify(browserStorage())).not.toContain('synthetic secret');
      },
    );

    it('marks the others too when a part of a value is missing', async () => {
      const tab = createTab();

      await tab.load();

      const fixture = TestBed.createComponent(PartsHost);
      const { fields, form } = fixture.componentInstance;

      fixture.detectChanges();
      await tab.settle();
      form.fields.code().value.set('synthetic secret');
      await form.save();
      await tab.settle();

      expect(fields.code).not.toHaveProperty('secret');
      expect(JSON.stringify(browserStorage())).toContain('filamentry.unsettled.');
      expect(JSON.stringify(browserStorage())).not.toContain('synthetic secret');
    });

    it('keeps nothing at all of a form that says so', async () => {
      const tab = createTab();
      const overrides = { keepsNothing: true };

      await tab.load();

      const { close } = await tab.send('lost', { name: 'Black E' }, overrides);

      expect(typedValuesInBrowser()).toEqual([]);

      tab.server.canBeReached = false;
      tab.session.set('signed_out');
      await tab.settle();
      expect(typedValuesInBrowser()).toEqual([]);
      close();
      expect(typedValuesInBrowser()).toEqual([]);

      await tab.load();
      expect(tab.pending().hasAny()).toBe(false);
      expect(tab.toasts.noAnswer).not.toHaveBeenCalled();
    });
  });
});

@Component({
  imports: [FormField, TextField],
  template: `
    <app-text-field label="Name" [formField]="form.fields.name" />
    <app-text-field
      label="Code"
      [type]="input.type"
      [autocomplete]="input.autocomplete"
      [formField]="form.fields.code"
    />
  `,
})
class SecretHost {
  static input: { type: 'text' | 'password'; autocomplete: string };

  readonly input = SecretHost.input;

  readonly form = createEditForm<{ name: string; code: string }>({
    id: 'secret',
    record: { values: { name: '', code: '' }, version: null },
    fields: {
      name: { label: 'Name', noun: 'the name' },
      code: { label: 'Code', noun: 'the code' },
    },
    send: () => throwError(() => NO_CONNECTION),
    readStored: () => of(null),
    whenClosed: {
      name: ({ name }) => name,
      about: 'Setup',
      reopen: () => undefined,
      saved: () => undefined,
    },
  });
}

interface Parts {
  loadedAt: { day: string; time: string | undefined };
  code: string;
}

@Component({
  imports: [FormField, TextField],
  template: `<app-text-field label="Code" type="password" [formField]="form.fields.code" />`,
})
class PartsHost {
  readonly fields: EditFormOptions<Parts, unknown>['fields'] = {
    loadedAt: { label: 'Loaded', noun: 'the time' },
    code: { label: 'Code', noun: 'the code' },
  };

  readonly form = createEditForm<Parts>({
    id: 'parts',
    record: {
      values: { loadedAt: { day: '2026-01-15', time: undefined }, code: '' },
      version: null,
    },
    fields: this.fields,
    send: () => throwError(() => NO_CONNECTION),
    readStored: () => of(null),
    whenClosed: {
      name: () => 'the time',
      about: 'Time',
      reopen: () => undefined,
      saved: () => undefined,
    },
  });
}
