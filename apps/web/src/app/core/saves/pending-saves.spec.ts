import { EnvironmentInjector, createEnvironmentInjector } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { NEVER, Observable, of, throwError } from 'rxjs';

import { ApiProblem } from '../api/problem';
import { ClosedForm, PendingSaves } from './pending-saves';
import { NO_CONNECTION, apiProblem, fakeSaving, problemBody } from './save-testing';
import { SaveEnd, TrackedSave } from './tracked-save';

const PROXY_PAGE = new ApiProblem({
  kind: 'unexpected',
  status: 413,
  code: 'unexpected_response',
  detail: '',
});

function setup() {
  const { lookUps, session, providers } = fakeSaving();

  TestBed.configureTestingModule({ providers });

  const pending = TestBed.inject(PendingSaves);
  const keys: string[] = [];
  let answers: (Observable<string> | ApiProblem)[] = [];

  return {
    pending,
    lookUps,
    session,
    keys,

    /** The answers to the tries, one after the other. */
    start: (...replies: (Observable<string> | ApiProblem)[]) => {
      answers = replies;

      return pending.start<string>({
        send: (key) => {
          const answer = answers.shift()!;

          keys.push(key);
          return answer instanceof ApiProblem ? throwError(() => answer) : answer;
        },
        readSaved: () => of('read afresh'),
      });
    },
  };
}

/** Null while nobody knows. */
async function endOf(save: TrackedSave<string>): Promise<SaveEnd<string> | null> {
  return Promise.race([save.ended, vi.advanceTimersByTimeAsync(0).then(() => null)]);
}

function hideTab(isHidden: boolean): void {
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(isHidden);
  document.dispatchEvent(new Event('visibilitychange'));
}

/** Whether closing the tab shows the question of the browser. */
function asksBeforeClosingTab(): boolean {
  return !window.dispatchEvent(new Event('beforeunload', { cancelable: true }));
}

beforeEach(() => vi.useFakeTimers());

afterEach(() => {
  TestBed.resetTestingModule();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe('a first try', () => {
  it('ends with the answer, and asks nothing', async () => {
    const { start, lookUps } = setup();

    expect(await start(of('saved')).send()).toEqual({ kind: 'done', saved: 'saved' });
    expect(lookUps.asked).toHaveLength(0);
  });

  it.each([
    apiProblem('disk_full', 507),
    apiProblem('database_not_ready', 503),
    apiProblem('too_many_requests', 429),
    apiProblem('not_signed_in', 401),
  ])('ends with a refusal that the API explains: $status $code', async (problem) => {
    const { start, lookUps } = setup();

    expect(await start(problem).send()).toEqual({ kind: 'refused', problem });
    expect(lookUps.asked).toHaveLength(0);
  });

  it.each([
    NO_CONNECTION,
    PROXY_PAGE,
    apiProblem('internal_error', 500),
    apiProblem('something_else', 500),
    apiProblem('idempotency_key_reused'),
  ])('proves nothing with $status $code, and is looked up at once', async (problem) => {
    const { pending, start, lookUps } = setup();
    const save = start(problem);

    expect(await save.send()).toBeNull();
    expect(save.isWaiting()).toBe(true);
    expect(pending.waiting()).toBe(1);
    expect(lookUps.asked).toEqual([save.key]);
  });

  it('counts as no answer after 15 s', async () => {
    const { start } = setup();
    const save = start(NEVER);
    const answer = save.send();

    await vi.advanceTimersByTimeAsync(14_999);
    expect(save.isWaiting()).toBe(false);

    await vi.advanceTimersByTimeAsync(1);
    expect(await answer).toBeNull();
  });
});

describe('after a try without an answer', () => {
  it.each([
    apiProblem('database_not_ready', 503),
    apiProblem('not_signed_in', 401),
    apiProblem('too_many_requests', 429),
    apiProblem('idempotency_key_reused'),
    apiProblem('disk_full', 507),
    apiProblem('internal_error', 500, { isAboutKey: true }),
  ])('a second try with $status $code changes nothing', async (problem) => {
    const { start, keys } = setup();
    const save = start(NO_CONNECTION, problem);

    await save.send();
    expect(await save.send()).toBeNull();
    expect(save.isWaiting()).toBe(true);
    expect(keys).toEqual([save.key, save.key]);
  });

  it('a second try ends it with a success, or a refusal about the key', async () => {
    const { start } = setup();
    const done = start(NO_CONNECTION, of('saved'));

    await done.send();
    expect(await done.send()).toEqual({ kind: 'done', saved: 'saved' });

    const problem = apiProblem('disk_full', 507, { isAboutKey: true });
    const refused = start(NO_CONNECTION, problem);

    await refused.send();
    expect(await refused.send()).toEqual({ kind: 'refused', problem });
  });

  it('a closed key means that it never arrived', async () => {
    const { start } = setup();
    const save = start(NO_CONNECTION, apiProblem('request_closed'));

    await save.send();
    expect(await save.send()).toMatchObject({ kind: 'closed' });
  });
});

describe('the look-up', () => {
  it('reads what was saved afresh, and never takes the stored result for it', async () => {
    const { start, lookUps, pending } = setup();
    const save = start(NO_CONNECTION);

    lookUps.answer = { state: 'done', result: { id: '7' } };
    await save.send();

    expect(await endOf(save)).toEqual({ kind: 'done', saved: 'read afresh' });
    expect(pending.hasAny()).toBe(false);
  });

  it('says nothing yet while the saved thing cannot be read', async () => {
    const { pending, lookUps } = setup();
    let isReadable = false;
    const save = pending.start<string>({
      send: () => throwError(() => NO_CONNECTION),
      readSaved: () => (isReadable ? of('read') : throwError(() => apiProblem('x', 503))),
    });

    lookUps.answer = { state: 'done' };
    await save.send();
    expect(await endOf(save)).toBeNull();

    isReadable = true;
    await vi.advanceTimersByTimeAsync(10_000);
    expect(await endOf(save)).toEqual({ kind: 'done', saved: 'read' });
  });

  it('gives the reason of a refusal, and general words without a known one', async () => {
    const { start, lookUps } = setup();
    const known = start(NO_CONNECTION);

    lookUps.answer = {
      state: 'refused',
      problem: problemBody('name_taken', 409, 'Taken.'),
    };
    await known.send();
    expect(await endOf(known)).toMatchObject({ kind: 'refused', problem: { detail: 'Taken.' } });

    const unknown = start(NO_CONNECTION);

    lookUps.answer = {
      state: 'refused',
      problem: problemBody('internal_error', 500, 'Raw.'),
    };
    await unknown.send();
    expect(await endOf(unknown)).toMatchObject({
      problem: { status: 500, detail: 'Something went wrong. Try again.' },
    });
  });

  it.each([
    { state: 'working' } as const,
    apiProblem('database_not_ready', 503),
    apiProblem('internal_error', 500),
    NO_CONNECTION,
  ])('asks again every 10 s after %o', async (answer) => {
    const { start, lookUps } = setup();
    const save = start(NO_CONNECTION);

    lookUps.answer = answer;
    await save.send();
    await vi.advanceTimersByTimeAsync(9_999);
    expect(lookUps.asked).toHaveLength(1);

    await vi.advanceTimersByTimeAsync(1);
    expect(lookUps.asked).toHaveLength(2);
    expect(save.isWaiting()).toBe(true);
  });

  it('waits after 429 as long as the server wants, also for "Check again"', async () => {
    const { pending, start, lookUps } = setup();
    const save = start(NO_CONNECTION);

    lookUps.answer = apiProblem('too_many_requests', 429, { context: { retry_after_s: 25 } });
    await save.send();
    await vi.advanceTimersByTimeAsync(24_000);
    await pending.lookUp(save);
    expect(lookUps.asked).toHaveLength(1);

    await vi.advanceTimersByTimeAsync(10_000);
    expect(lookUps.asked).toHaveLength(2);
  });

  it('is all that is left without the values: one press asks once, and not before 429 allows it', async () => {
    const { start, lookUps, keys } = setup();
    const save = start(NO_CONNECTION);

    await save.send();
    save.dropRequest();
    expect(await save.send()).toBeNull();
    expect(lookUps.asked).toHaveLength(2);

    lookUps.answer = apiProblem('too_many_requests', 429, { context: { retry_after_s: 25 } });
    await save.send();
    expect(lookUps.asked).toHaveLength(3);

    lookUps.answer = { state: 'done' };
    expect(await save.send()).toBeNull();
    expect(lookUps.asked).toHaveLength(3);

    await vi.advanceTimersByTimeAsync(25_000);
    expect(await save.send()).toEqual({ kind: 'done', saved: 'read afresh' });
    expect(keys).toHaveLength(1);
  });

  it('takes at most 15 s, and goes on after that', async () => {
    const { pending, start, lookUps } = setup();
    const save = start(NO_CONNECTION);

    lookUps.answer = 'silent';
    await save.send();

    const checked = vi.fn();

    void pending.lookUp(save).then(checked);
    await vi.advanceTimersByTimeAsync(15_000);
    expect(checked).toHaveBeenCalled();
    expect(save.isWaiting()).toBe(true);
  });

  it('asks nothing in a hidden tab, and at once when it is back', async () => {
    const { start, lookUps } = setup();

    await start(NO_CONNECTION).send();
    hideTab(true);
    await vi.advanceTimersByTimeAsync(60_000);
    expect(lookUps.asked).toHaveLength(1);

    hideTab(false);
    expect(lookUps.asked).toHaveLength(2);
  });

  it('waits for the sign-in and then goes on with the same key', async () => {
    const { start, lookUps, session } = setup();
    const save = start(NO_CONNECTION);

    await save.send();
    session.set('signed_out');
    TestBed.tick();
    await vi.advanceTimersByTimeAsync(60_000);
    expect(lookUps.asked).toHaveLength(1);

    session.set('signed_in');
    TestBed.tick();
    expect(lookUps.asked).toEqual([save.key, save.key]);
  });

  it('does not close the key under a second try that is on its way', async () => {
    const { start, lookUps } = setup();
    const save = start(NO_CONNECTION, NEVER);

    await save.send();
    await vi.advanceTimersByTimeAsync(9_000);
    void save.send();
    await vi.advanceTimersByTimeAsync(5_000);

    expect(lookUps.asked).toHaveLength(1);
  });
});

describe('a form that closed', () => {
  function closedForm(save: TrackedSave<string>) {
    const saved = vi.fn();
    const released = vi.fn();
    const form: ClosedForm<string, string> = {
      id: 'add-spool',
      name: 'Black E',
      title: 'Black E',
      about: 'New spool',
      reopen: vi.fn(),
      contents: 'typed',
      save,
      problem: null,
      saved,
      released,
    };

    return { form, saved, released };
  }

  it('gives its message when it was saved after all', async () => {
    const { pending, start, lookUps } = setup();
    const save = start(NO_CONNECTION);

    await save.send();

    const { form, saved, released } = closedForm(save);

    pending.keep(form);
    lookUps.answer = { state: 'done' };
    await pending.lookUpNow();
    await vi.advanceTimersByTimeAsync(0);

    expect(saved).toHaveBeenCalledWith('read afresh');
    expect(released).toHaveBeenCalled();
    expect(pending.hasAny()).toBe(false);
  });

  it('counts as unsaved when it never arrived, until it is opened again', async () => {
    const { pending, start, lookUps } = setup();
    const save = start(NO_CONNECTION);

    await save.send();
    pending.keep(closedForm(save).form);
    expect(pending.unsaved()).toHaveLength(0);

    lookUps.answer = { state: 'closed' };
    await pending.lookUpNow();
    await vi.advanceTimersByTimeAsync(0);

    expect(pending.unsaved()).toMatchObject([{ name: 'Black E' }]);
    expect(pending.take('add-spool')).toMatchObject({ contents: 'typed' });
    expect(pending.hasAny()).toBe(false);
  });

  it('leaves a try alone that gets no answer after its page is gone', async () => {
    const page = createEnvironmentInjector([PendingSaves], TestBed.inject(EnvironmentInjector));
    const save = page.get(PendingSaves).start({ send: () => NEVER });
    const sent = save.send();

    page.destroy();
    await vi.advanceTimersByTimeAsync(15_000);

    expect(await sent).toBeNull();
    expect(save.isWaiting()).toBe(false);
  });

  it('makes the browser ask before the tab closes, for as long as something can be lost', async () => {
    const { pending, start, lookUps } = setup();

    expect(asksBeforeClosingTab()).toBe(false);

    const save = start(NO_CONNECTION);

    await save.send();
    expect(asksBeforeClosingTab()).toBe(true);

    pending.keep(closedForm(save).form);
    lookUps.answer = { state: 'closed' };
    await pending.lookUpNow();
    await vi.advanceTimersByTimeAsync(0);
    expect(asksBeforeClosingTab()).toBe(true);

    pending.discardUnsaved(pending.unsaved());
    expect(asksBeforeClosingTab()).toBe(false);
  });

  it('says nothing any more after everything was discarded', async () => {
    const { pending, start, lookUps } = setup();
    const save = start(NO_CONNECTION);

    await save.send();

    const { form, saved } = closedForm(save);

    pending.keep(form);
    pending.discardAll();
    lookUps.answer = { state: 'done' };
    await vi.advanceTimersByTimeAsync(60_000);

    expect(pending.hasAny()).toBe(false);
    expect(saved).not.toHaveBeenCalled();
    expect(lookUps.asked).toHaveLength(1);
  });
});

it('freezes supplied fields for a quick retry and starts a fresh key for an override', async () => {
  const { pending } = setup();
  const body = { lines: [{ grams: '12.345' }], override_tokens: [] as string[] };
  const sent: { key: string; body: typeof body }[] = [];
  const send = (snapshot: typeof body, key: string) => {
    sent.push({ key, body: snapshot });

    return sent.length === 1 ? throwError(() => NO_CONNECTION) : of('done');
  };
  const save = pending.startQuick(body, send);

  expect(await save.send()).toBeNull();
  body.lines[0].grams = '0';
  expect(await save.send()).toEqual({ kind: 'done', saved: 'done' });
  expect(sent[1]).toEqual(sent[0]);
  expect(sent[1].body.lines[0].grams).toBe('12.345');
  body.override_tokens.push('example-consent');
  await pending.startQuick(body, send).send();
  expect(sent[2].key).not.toBe(sent[0].key);
  expect(sent[2].body).toEqual(body);
});
