import {
  EnvironmentInjector,
  createEnvironmentInjector,
  runInInjectionContext,
  signal,
} from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Subject, of } from 'rxjs';

import { PendingSaves } from '../../../../core/saves/pending-saves';
import { NO_CONNECTION, apiProblem, fakeSaving } from '../../../../core/saves/save-testing';
import { Toasts } from '../../toast/toasts';
import { ImmediateSaveOptions, createImmediateSave } from './immediate-save';

function setup(options: Partial<ImmediateSaveOptions<boolean>> = {}) {
  const { lookUps, providers } = fakeSaving();
  const error = vi.fn();

  TestBed.configureTestingModule({
    providers: [...providers, { provide: Toasts, useValue: { error } }],
  });

  const current = signal(false);
  const sent: { state: boolean; key: string; answer: Subject<void> }[] = [];

  /** The page with the control opens, or another place that shows the same item. */
  const open = (others: Partial<ImmediateSaveOptions<boolean>> = {}) => {
    const injector = createEnvironmentInjector([], TestBed.inject(EnvironmentInjector));
    const save = runInInjectionContext(injector, () =>
      createImmediateSave<boolean>({ ...control, ...others }),
    );

    return { save, leavePage: () => injector.destroy() };
  };

  const control: ImmediateSaveOptions<boolean> = {
    id: 'suggest-tags',
    name: 'Suggest tags',
    current,
    send: (state, key) => {
      const answer = new Subject<void>();

      sent.push({ state, key, answer });
      return answer;
    },
    ...options,
  };

  const { save, leavePage } = open();

  return {
    save,
    current,
    open,
    sent,
    lookUps,
    error,
    leavePage,
    states: () => sent.map(({ state }) => state),
    lookUp: async () => {
      await TestBed.inject(PendingSaves).lookUpNow();
      await vi.advanceTimersByTimeAsync(0);
    },
    tap: async (state: boolean) => {
      save.set(state);
      await vi.advanceTimersByTimeAsync(300);
    },
    answer: async (index: number, refusal?: unknown) => {
      const { answer } = sent[index];

      if (refusal) {
        answer.error(refusal);
      } else {
        answer.next();
      }

      await vi.advanceTimersByTimeAsync(0);
    },
  };
}

describe('createImmediateSave', () => {
  beforeEach(() => vi.useFakeTimers());

  afterEach(() => {
    TestBed.resetTestingModule();
    vi.useRealTimers();
  });

  it('shows the change at once and sends only the last of quick taps after 300 ms', async () => {
    const { save, states, answer } = setup();

    save.set(true);
    vi.advanceTimersByTime(200);
    save.set(false);
    vi.advanceTimersByTime(200);
    save.set(true);
    expect(save.state()).toBe(true);
    expect(states()).toEqual([]);

    vi.advanceTimersByTime(300);
    expect(states()).toEqual([true]);

    await answer(0);
    expect(save.status()).toBe('saved');
    expect(save.state()).toBe(true);
  });

  it('sends nothing when the taps end where they began', async () => {
    const { save, tap, states } = setup();

    save.set(true);
    await tap(false);

    expect(states()).toEqual([]);
    expect(save.status()).toBe('idle');
  });

  it('goes back and says why when the server says no', async () => {
    const { save, tap, answer, error } = setup();

    await tap(true);
    await answer(0, apiProblem('disk_full', 507));

    expect(save.state()).toBe(false);
    expect(save.status()).toBe('failed');
    expect(save.problem()?.code).toBe('disk_full');
    expect(error).not.toHaveBeenCalled();
  });

  it('stays as it was set without an answer, until the look-up knows', async () => {
    const { save, tap, answer, lookUps, lookUp } = setup();

    await tap(true);
    await answer(0, NO_CONNECTION);
    expect(save.state()).toBe(true);
    expect(save.status()).toBe('checking');

    lookUps.answer = { state: 'done' };
    await lookUp();
    expect(save.state()).toBe(true);
    expect(save.status()).toBe('saved');

    lookUps.answer = NO_CONNECTION;
    await tap(false);
    await answer(1, NO_CONNECTION);
    lookUps.answer = { state: 'closed' };
    await lookUp();
    expect(save.state()).toBe(true);
    expect(save.status()).toBe('failed');
  });

  it('sends what is tapped meanwhile after the look-up, with the version found then', async () => {
    const readNewest = vi.fn(() => of(true));
    const { save, tap, answer, lookUps, lookUp, states, sent } = setup({ readNewest });

    await tap(true);
    await answer(0, NO_CONNECTION);
    await tap(false);
    expect(save.state()).toBe(false);
    expect(states()).toEqual([true]);

    lookUps.answer = { state: 'done' };
    await lookUp();
    expect(readNewest).toHaveBeenCalledOnce();
    expect(states()).toEqual([true, false]);
    expect(sent[1].key).not.toBe(sent[0].key);

    await answer(1);
    expect(save.state()).toBe(false);
    expect(save.status()).toBe('saved');
  });

  it('waits for the running request, so that the last state wins', async () => {
    const { save, tap, answer, states } = setup();

    await tap(true);
    await tap(false);
    expect(states()).toEqual([true]);

    await answer(0);
    expect(save.state()).toBe(false);
    expect(states()).toEqual([true, false]);

    await answer(1);
    expect(save.state()).toBe(false);
    expect(save.status()).toBe('saved');
  });

  it('goes on in a new control after coming back, and the last tap wins', async () => {
    const { tap, answer, lookUps, lookUp, states, leavePage, open } = setup();

    await tap(true);
    await answer(0, NO_CONNECTION);
    await tap(false);
    leavePage();

    const again = open().save;

    expect(again.status()).toBe('checking');
    expect(again.state()).toBe(false);

    again.set(true);
    await vi.advanceTimersByTimeAsync(300);
    expect(states()).toEqual([true]);

    lookUps.answer = { state: 'closed' };
    await lookUp();
    expect(states()).toEqual([true, true]);

    await answer(1);
    expect(again.state()).toBe(true);
    expect(again.status()).toBe('saved');
  });

  it('starts afresh in a new control once nothing is open any more', async () => {
    const { tap, answer, leavePage, open } = setup();

    await tap(true);
    await answer(0);
    leavePage();

    const again = open().save;

    expect(again.status()).toBe('idle');
    expect(again.state()).toBe(false);
  });

  it('keeps what is saved while other controls for the item come and go', async () => {
    const { save, tap, answer, open } = setup();
    const drawer = open({ current: () => false });

    await tap(true);
    await answer(0);
    expect(drawer.save.state()).toBe(true);

    drawer.leavePage();
    expect(save.state()).toBe(true);

    // It still has the row as it was loaded.
    expect(open({ current: () => false }).save.state()).toBe(true);
    expect(save.state()).toBe(true);
  });

  it('takes the fresher state of a new control as long as nothing was saved here', async () => {
    const { save, open, states } = setup();

    expect(save.state()).toBe(false);

    // Another device set it since the list was loaded.
    const drawer = open({ current: () => true }).save;

    expect(save.state()).toBe(true);
    expect(drawer.state()).toBe(true);

    drawer.set(false);
    await vi.advanceTimersByTimeAsync(300);
    expect(states()).toEqual([false]);
  });

  it('goes by the version when the controls know it, whichever opened last', async () => {
    const { save, tap, answer, open } = setup({ version: () => 3 });

    expect(open({ current: () => true, version: () => 2 }).save.state()).toBe(false);
    expect(open({ current: () => true, version: () => 4 }).save.state()).toBe(true);

    await tap(false);
    await answer(0);

    // From before the own save, and from after it.
    open({ current: () => true, version: () => 4 });
    expect(save.state()).toBe(false);
    open({ current: () => true, version: () => 6 });
    expect(save.state()).toBe(true);
  });

  it('follows any of its controls whose own value changes', async () => {
    const { save, tap, answer, open, current } = setup();

    open({ current: () => false });
    expect(save.state()).toBe(false);
    current.set(true);
    expect(save.state()).toBe(true);

    await tap(false);
    await answer(0);
    expect(save.state()).toBe(false);

    current.set(false);
    expect(save.state()).toBe(false);
    current.set(true);
    expect(save.state()).toBe(true);
  });

  it('does not wait in a new control for what was discarded', async () => {
    const { tap, answer, leavePage, open, states } = setup();

    await tap(true);
    await answer(0, NO_CONNECTION);
    leavePage();
    TestBed.inject(PendingSaves).discardAll();

    const again = open().save;

    expect(again.status()).toBe('idle');
    expect(again.state()).toBe(false);

    again.set(true);
    await vi.advanceTimersByTimeAsync(300);
    expect(states()).toEqual([true, true]);
  });

  it('offers the newest value when it changed on another device', async () => {
    const { save, tap, answer, error } = setup({ readNewest: () => of(true) });

    await tap(true);
    await answer(0, apiProblem('changed_elsewhere'));
    expect(save.state()).toBe(false);
    expect(error.mock.calls[0][0]).toBe('Changed on another device');

    await error.mock.calls[0][1].action.run();
    expect(save.state()).toBe(true);
    expect(save.status()).toBe('idle');
  });

  it('still sends a change when the page is left right after it, and tells when it is refused', async () => {
    const { save, leavePage, states, answer, error } = setup();

    save.set(true);
    leavePage();
    expect(states()).toEqual([true]);

    await answer(0, apiProblem('disk_full', 507));
    expect(error).toHaveBeenCalledOnce();

    error.mock.calls[0][1].action.run();
    expect(states()).toEqual([true, true]);
  });
});
