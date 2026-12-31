import { TestBed } from '@angular/core/testing';
import { NEVER, Observable, of, throwError } from 'rxjs';

import { cleanUpPage, setUpSurfaces } from '../../shared/ui/surface/surface-testing';
import { ApiProblem } from '../api/problem';
import { ANSWER_LIMIT_MS } from './answer-limit';
import { ItemAnswers, readItemAnswers } from './item-answers';
import { PendingSaves } from './pending-saves';
import { SaveAction, SaveActions } from './save-actions';
import { SaveOutcomes } from './save-outcomes';
import { FakeLookUps, NO_CONNECTION, apiProblem } from './save-testing';

async function setup() {
  const lookUps = new FakeLookUps();

  await setUpSurfaces({ providers: [{ provide: SaveOutcomes, useValue: lookUps }] });
  vi.useFakeTimers();

  const keys: string[] = [];

  /** Archiving Fan guard, with these answers one after the other. */
  const archive = (...answers: (Observable<unknown> | ApiProblem)[]): SaveAction<unknown> => ({
    doing: 'archiving Fan guard',
    notDone: 'Fan guard isn’t archived.',
    send: (key) => {
      const answer = answers.shift()!;

      keys.push(key);
      return answer instanceof ApiProblem ? throwError(() => answer) : answer;
    },
    done: () => ({
      text: 'Fan guard archived',
      undo: {
        doing: 'putting Fan guard back',
        notDone: 'Couldn’t undo this.',
        send: () => of(null),
        done: () => ({ text: 'Fan guard is back in the library' }),
      },
    }),
  });

  return {
    actions: TestBed.inject(SaveActions),
    keys,
    archive,
    lookUp: async (answer: FakeLookUps['answer']) => {
      lookUps.answer = answer;
      await TestBed.inject(PendingSaves).lookUpNow();
      await vi.advanceTimersByTimeAsync(0);
    },
  };
}

function shown(): string {
  TestBed.tick();

  return document.querySelector('app-toast span')?.textContent ?? '';
}

async function press(label: string): Promise<void> {
  TestBed.tick();
  [...document.querySelectorAll<HTMLElement>('app-toast button')]
    .find((button) => button.textContent?.trim() === label)!
    .click();
  await vi.advanceTimersByTimeAsync(0);
}

afterEach(() => {
  vi.useRealTimers();
  cleanUpPage();
});

describe('an action without a form', () => {
  it('says that it worked, and can be undone', async () => {
    const { actions, archive } = await setup();

    expect(await actions.run(archive(of(null)))).toBe('done');
    expect(shown()).toBe('Fan guard archived');

    await press('Undo');
    expect(shown()).toBe('Fan guard is back in the library');
  });

  it('closes its older error once the same thing works', async () => {
    const { actions, archive } = await setup();

    await actions.run(archive(apiProblem('disk_full', 507)));
    await actions.run(archive(of(null)));

    expect(shown()).toBe('Fan guard archived');
  });

  it('says why the server refused it; trying again is a new save', async () => {
    const { actions, archive, keys } = await setup();

    expect(await actions.run(archive(apiProblem('disk_full', 507), of(null)))).toBe('refused');
    expect(shown()).toBe('Fan guard isn’t archived. Why: disk_full.');

    await press('Try again');
    expect(shown()).toBe('Fan guard archived');
    expect(keys[1]).not.toBe(keys[0]);
  });

  it('says that nobody knows, until its own result takes that place', async () => {
    const { actions, archive, lookUp } = await setup();

    expect(await actions.run(archive(NO_CONNECTION))).toBe('no_answer');
    expect(shown()).toBe('No answer about archiving Fan guard. It may have worked.');

    await press('Check again');
    expect(shown()).toContain('No answer');

    await lookUp({ state: 'done' });
    expect(shown()).toBe('Fan guard archived');
  });

  it('says nothing about an action that was let go of before its answer', async () => {
    const { actions, archive } = await setup();
    const running = actions.run(archive(NEVER));

    TestBed.inject(PendingSaves).discardAll();
    await vi.advanceTimersByTimeAsync(ANSWER_LIMIT_MS);

    expect(await running).toBe('no_answer');
    expect(shown()).toBe('');
  });

  it('only says that it did not work once the server never saw it', async () => {
    const { actions, archive, lookUp } = await setup();

    await actions.run(archive(NO_CONNECTION));
    await lookUp({ state: 'closed' });

    expect(shown()).toBe('Fan guard isn’t archived. Something went wrong.');
  });
});

describe('an action on several items', () => {
  const answer = {
    items: [
      { id: 'a', state: 'done' },
      { id: 'b', state: 'refused', problem: { code: 'in_plan', status: 409, detail: 'Planned.' } },
      { id: 'c', state: 'done' },
    ],
  };

  function archiveAll(sent: Observable<unknown>) {
    const answers: (ItemAnswers | null)[] = [];
    const action: SaveAction<unknown> = {
      doing: 'archiving 3 models',
      notDone: 'The 3 models aren’t archived.',
      send: () => sent,
      readStored: (result) => of(result),
      done: (result) => {
        const read = readItemAnswers(result);

        answers.push(read);

        return { text: `${read?.done.length} archived` };
      },
    };

    return { action, answers };
  }

  it('tells per item what happened, also when only the look-up knows', async () => {
    const { actions, lookUp } = await setup();
    const { action, answers } = archiveAll(throwError(() => NO_CONNECTION));

    expect(await actions.run(action)).toBe('no_answer');
    await lookUp({ state: 'done', result: answer });

    expect(answers).toHaveLength(1);
    expect(answers[0]?.done).toEqual(['a', 'c']);
    expect(answers[0]?.failed.map(({ id }) => id)).toEqual(['b']);
    expect(shown()).toBe('2 archived');
  });
});

describe('readItemAnswers', () => {
  it('tells what happened per item', () => {
    const problem = { code: 'in_plan', status: 409, detail: 'It’s in your plan.' };
    const answers = readItemAnswers({
      items: [
        { id: 'a', state: 'done' },
        { id: 'b', state: 'refused', problem },
      ],
    });

    expect(answers?.done).toEqual(['a']);
    expect(answers?.failed).toMatchObject([{ id: 'b', problem: { code: 'in_plan' } }]);
  });

  it('does not count an item as failed while its state is open or unknown', () => {
    const answers = readItemAnswers({
      items: [
        { id: 'a', state: 'working' },
        { id: 'b', state: 'something new' },
      ],
    });

    expect(answers).toEqual({ done: [], failed: [], unknown: ['a', 'b'] });
  });

  it('knows nothing from an answer without items', () => {
    expect(readItemAnswers({ id: '7' })).toBeNull();
    expect(readItemAnswers(null)).toBeNull();
  });
});
