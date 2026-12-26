import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Subject } from 'rxjs';

import { ApiProblem } from '../api/problem';
import { Page, createListResource } from './list-resource';
import { createResource } from './resource';
import { SessionCache } from './session-cache';

function problem(status: number, code: string, context: Record<string, unknown> = {}) {
  return new ApiProblem({ kind: 'problem', status, code, detail: code, context });
}

function setup() {
  const id = signal<string | undefined>('a');
  const calls: { id: string; answer: Subject<string> }[] = [];
  const resource = TestBed.runInInjectionContext(() =>
    createResource<string, string>({
      params: id,
      load: (value) => {
        const answer = new Subject<string>();

        calls.push({ id: value, answer });
        return answer;
      },
      isEmpty: (value) => value === '',
    }),
  );

  TestBed.tick();

  const answer = (text: string) => calls.at(-1)!.answer.next(text);
  const fail = (status = 500) => calls.at(-1)!.answer.error(problem(status, 'broken'));
  const show = (value: string) => {
    id.set(value);
    TestBed.tick();
  };

  return { resource, calls, answer, fail, show };
}

describe('createResource', () => {
  it('keeps loading, empty, failed and ready apart', () => {
    const { resource, answer, fail } = setup();

    expect(resource.status()).toBe('loading');

    fail();
    expect(resource.status()).toBe('failed');

    resource.reload();
    answer('');
    expect(resource.status()).toBe('empty');
    expect(resource.problem()).toBeNull();
  });

  it('keeps the last data and its age when a refresh fails', () => {
    vi.useFakeTimers();

    const { resource, answer, fail } = setup();

    answer('model a');
    resource.reload();
    expect(resource.refreshing()).toBe(true);

    fail();
    vi.advanceTimersByTime(90_000);

    expect(resource.status()).toBe('ready');
    expect(resource.data()).toBe('model a');
    expect(resource.refreshFailed()).toBe(true);
    expect(resource.ageSeconds()).toBe(90);

    vi.useRealTimers();
  });

  it('drops data of something that no longer exists', () => {
    const { resource, answer, fail } = setup();

    answer('model a');
    resource.reload();
    fail(404);

    expect(resource.status()).toBe('failed');
  });

  it('cancels an outdated request and never shows one item as another', () => {
    const { resource, calls, answer, show } = setup();

    answer('model a');
    show('b');
    expect(resource.data()).toBeUndefined();

    const second = calls.at(-1)!.answer;

    show('c');

    expect(second.observed).toBe(false);
  });

  it('forgets everything on sign-out', () => {
    const { resource, answer } = setup();

    answer('model a');
    TestBed.inject(SessionCache).clear();

    expect(resource.data()).toBeUndefined();
    expect(resource.status()).toBe('idle');

    TestBed.inject(SessionCache).restore();
    TestBed.tick();

    expect(resource.status()).toBe('loading');
  });

  it('takes the answer of a save only for what was saved', () => {
    const { resource, answer, show } = setup();

    answer('model a');

    const storeA = resource.setter();

    storeA('model a, saved');
    expect(resource.data()).toBe('model a, saved');

    show('b');
    storeA('model a, late');

    expect(resource.data()).toBeUndefined();
    expect(resource.status()).toBe('loading');
  });
});

describe('createListResource', () => {
  it('pages, keeps the old page while the next loads and knows an empty list', () => {
    const page = signal(1);
    const answers: Subject<Page<number>>[] = [];
    const requests: number[] = [];
    const list = TestBed.runInInjectionContext(() =>
      createListResource<string, number>({
        params: () => '',
        page,
        pageSize: 2,
        load: (_, { offset }) => {
          requests.push(offset);
          answers.push(new Subject());
          return answers.at(-1)!;
        },
      }),
    );

    TestBed.tick();
    expect(list.total()).toBeNull();

    answers[0].next({ items: [1, 2], total: 3, limit: 2, offset: 0 });
    expect(list.pageCount()).toBe(2);
    expect(list.hasNextPage()).toBe(true);

    page.set(2);
    TestBed.tick();
    expect(requests).toEqual([0, 2]);
    expect(list.items()).toEqual([1, 2]);
    expect(list.outdated()).toBe(true);

    answers[1].next({ items: [], total: 2, limit: 2, offset: 2 });
    expect(list.beyondEnd()).toBe(true);

    list.reload();
    answers[2].next({ items: [], total: 0, limit: 2, offset: 2 });
    expect(list.status()).toBe('empty');
  });
});

describe('a list whose other page fails', () => {
  it('keeps the old rows, and going back to them loads nothing', () => {
    const page = signal(1);
    const answers: Subject<Page<number>>[] = [];
    const list = TestBed.runInInjectionContext(() =>
      createListResource<string, number>({
        params: () => '',
        page,
        pageSize: 2,
        load: () => {
          answers.push(new Subject());
          return answers.at(-1)!;
        },
      }),
    );

    TestBed.tick();
    answers[0].next({ items: [1, 2], total: 3, limit: 2, offset: 0 });
    page.set(2);
    TestBed.tick();
    answers[1].error(problem(500, 'broken'));

    expect(list.items()).toEqual([1, 2]);
    expect(list.outdated()).toBe(true);

    page.set(1);
    TestBed.tick();

    expect(answers).toHaveLength(2);
    expect(list.problem()).toBeNull();
    expect(list.outdated()).toBe(false);
  });
});
