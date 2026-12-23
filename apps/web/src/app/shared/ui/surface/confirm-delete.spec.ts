import { TestBed } from '@angular/core/testing';

import { PendingSaves } from '../../../core/saves/pending-saves';
import { SaveOutcomes } from '../../../core/saves/save-outcomes';
import { FakeLookUps, NO_CONNECTION, apiProblem } from '../../../core/saves/save-testing';
import { Toasts } from '../toast/toasts';
import { DeleteOptions, confirmDelete } from './confirm-delete';
import { cleanUpPage, find, openPanes, press, setUpSurfaces, settle } from './surface-testing';
import { Surfaces } from './surfaces';

let lookUps: FakeLookUps;

async function ask(options: Partial<DeleteOptions> = {}, phone = false) {
  lookUps = new FakeLookUps();

  const page = await setUpSurfaces({
    phone,
    providers: [{ provide: SaveOutcomes, useValue: lookUps }],
  });
  const ref = confirmDelete(TestBed.inject(Surfaces), {
    title: 'Delete 3 files?',
    names: ['a.stl', 'b.stl', 'c.pdf'],
    consequence: 'This can’t be undone.',
    keep: 'Keep files',
    delete: 'Delete 3 files',
    run: async () => undefined,
    origin: page.opener,
    ...options,
  });

  await settle();

  return { ...page, ref };
}

const deleteButton = () => find('[data-surface-main] button');

async function lookUp(answer: FakeLookUps['answer']): Promise<void> {
  lookUps.answer = answer;
  await TestBed.inject(PendingSaves).lookUpNow();
  await settle();
}

const names = () =>
  [...document.querySelectorAll('.cdk-overlay-pane li')].map((li) => li.textContent?.trim());

afterEach(() => {
  vi.useRealTimers();
  cleanUpPage();
});

describe('the delete dialog', () => {
  it.each([false, true])('starts on Keep; outside does nothing (phone: %s)', async (phone) => {
    const { ref, opener } = await ask({}, phone);

    expect(document.activeElement?.textContent).toContain('Keep files');

    document.body.click();
    await settle();
    expect(openPanes()).toHaveLength(1);

    press('Escape');
    await settle();
    await expect(ref.closed).resolves.toBeUndefined();
    expect(document.activeElement).toBe(opener);
  });

  it('names up to 5 things and counts the rest', async () => {
    await ask({ names: ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h'] });
    expect(names()).toEqual(['a', 'b', 'c', 'd', 'e', 'and 3 more']);
    cleanUpPage();

    await ask({ names: ['a', 'b', 'c', 'd', 'e'] });
    expect(names()).toEqual(['a', 'b', 'c', 'd', 'e']);
  });

  it('deletes once, however often it is pressed, and stays open until the answer', async () => {
    let answer!: () => void;
    const run = vi.fn(() => new Promise<void>((resolve) => (answer = resolve)));
    const { ref } = await ask({ run });

    deleteButton().click();
    deleteButton().click();
    press('Escape');
    await settle();
    expect(run).toHaveBeenCalledOnce();
    expect(openPanes()).toHaveLength(1);

    answer();
    await expect(ref.closed).resolves.toBe(true);
  });

  it('stays open when the server says no, says why, and tries again with a new key', async () => {
    const run = vi
      .fn((_key: string): Promise<unknown> => Promise.resolve())
      .mockRejectedValueOnce(apiProblem('being_read'));
    const { ref } = await ask({ run });

    deleteButton().click();
    await settle();
    expect(find('[role="alert"]').textContent).toContain('Nothing was deleted');
    expect(find('[role="alert"]').textContent).toContain('Why: being_read.');

    deleteButton().click();
    await expect(ref.closed).resolves.toBe(true);
    expect(run.mock.calls[1][0]).not.toBe(run.mock.calls[0][0]);
  });

  it('never says that nothing was deleted without an answer in 15 s', async () => {
    await ask({ run: () => new Promise(() => undefined) });
    vi.useFakeTimers();

    deleteButton().click();
    await vi.advanceTimersByTimeAsync(14_999);
    TestBed.tick();
    expect(document.querySelector('[role="alert"]')).toBeNull();

    await vi.advanceTimersByTimeAsync(1);
    TestBed.tick();

    const text = find('[role="alert"]').textContent;

    expect(text).toContain('No answer. It may have worked.');
    expect(text).not.toContain('Nothing was deleted');
  });

  describe('without an answer', () => {
    async function askAndLose(options: Partial<DeleteOptions> = {}) {
      const run = vi.fn((_key: string) => Promise.reject(NO_CONNECTION));
      const page = await ask({ run, ...options });

      deleteButton().click();
      await settle();

      return { ...page, run };
    }

    it('looks it up on "Check again" and never deletes again by itself', async () => {
      const { ref, run } = await askAndLose();

      expect(document.activeElement?.textContent).toContain('Check again');

      lookUps.answer = { state: 'working' };
      deleteButton().click();
      await settle();
      expect(lookUps.asked).toHaveLength(2);
      expect(find('[role="alert"]').textContent).toContain('No answer');

      await lookUp({ state: 'done' });
      await expect(ref.closed).resolves.toBe(true);
      expect(run).toHaveBeenCalledOnce();
    });

    it('brings the question back when the server never saw it', async () => {
      await askAndLose();
      await lookUp({ state: 'closed' });

      expect(document.querySelector('[role="alert"]')).toBeNull();
      expect(deleteButton().textContent).toContain('Delete 3 files');
      expect(document.activeElement?.textContent).toContain('Keep files');
    });

    it('goes on after closing, and then says what came of it', async () => {
      const deletedLater = vi.fn();

      await askAndLose({ deletedLater });
      press('Escape');
      await settle();
      expect(openPanes()).toHaveLength(0);

      await lookUp({ state: 'done' });
      expect(deletedLater).toHaveBeenCalledOnce();
    });

    it('offers the question again when nothing is gone after closing', async () => {
      await askAndLose({ stillThere: 'The 3 files are still there.' });

      const error = vi.spyOn(TestBed.inject(Toasts), 'error');

      press('Escape');
      await settle();
      await lookUp({ state: 'closed' });

      const [text, options] = error.mock.calls[0];

      expect(text).toBe('The 3 files are still there. It didn’t reach the server.');

      void options?.action?.run();
      await settle();
      expect(openPanes()).toHaveLength(1);
    });
  });
});
