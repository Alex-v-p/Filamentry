import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Subject } from 'rxjs';

import { createImmediateSave } from './immediate-save';

function setup(initial = false) {
  const current = signal(initial);
  const sent: { state: boolean; key: string; answer: Subject<void> }[] = [];
  const save = TestBed.runInInjectionContext(() =>
    createImmediateSave<boolean>({
      current,
      send: (state, key) => {
        const answer = new Subject<void>();

        sent.push({ state, key, answer });
        return answer;
      },
    }),
  );

  return { save, sent, current };
}

describe('createImmediateSave', () => {
  beforeEach(() => vi.useFakeTimers());

  afterEach(() => vi.useRealTimers());

  it('shows the change at once and sends only the last of quick taps after 300 ms', () => {
    const { save, sent } = setup();

    save.set(true);
    vi.advanceTimersByTime(200);
    save.set(false);
    vi.advanceTimersByTime(200);
    save.set(true);
    expect(save.state()).toBe(true);
    expect(sent).toHaveLength(0);

    vi.advanceTimersByTime(300);
    expect(sent.map(({ state }) => state)).toEqual([true]);

    sent[0].answer.next();
    expect(save.status()).toBe('saved');
    expect(save.state()).toBe(true);
  });

  it('sends nothing when the taps end where they began', () => {
    const { save, sent } = setup();

    save.set(true);
    save.set(false);
    vi.advanceTimersByTime(300);

    expect(sent).toHaveLength(0);
    expect(save.status()).toBe('idle');
  });

  it('goes back when it fails or gets no answer within 15 s', () => {
    const { save, sent } = setup();

    save.set(true);
    vi.advanceTimersByTime(300);
    vi.advanceTimersByTime(15_000);

    expect(save.state()).toBe(false);
    expect(save.status()).toBe('failed');

    // The same wish again must not be done twice.
    save.set(true);
    vi.advanceTimersByTime(300);
    expect(sent[1].key).toBe(sent[0].key);
  });

  it('sends the old state too after a request that may have worked', () => {
    const { save, sent } = setup();

    save.set(true);
    vi.advanceTimersByTime(300);
    save.set(false);
    vi.advanceTimersByTime(15_000);

    expect(sent.map(({ state }) => state)).toEqual([true, false]);
  });

  it('waits for the running request, so that the last state wins', () => {
    const { save, sent } = setup();

    save.set(true);
    vi.advanceTimersByTime(300);
    save.set(false);
    vi.advanceTimersByTime(300);
    expect(sent).toHaveLength(1);

    sent[0].answer.next();
    expect(save.state()).toBe(false);
    expect(sent.map(({ state }) => state)).toEqual([true, false]);

    sent[1].answer.next();
    expect(save.state()).toBe(false);
    expect(save.status()).toBe('saved');
  });

  it('still sends a change when the page is left right after it', () => {
    const { save, sent } = setup();

    save.set(true);
    TestBed.resetTestingModule();

    expect(sent.map(({ state }) => state)).toEqual([true]);
  });
});
