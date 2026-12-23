import { TestBed } from '@angular/core/testing';

import { DeleteOptions, confirmDelete } from './confirm-delete';
import { cleanUpPage, find, openPanes, press, setUpSurfaces, settle } from './surface-testing';
import { Surfaces } from './surfaces';

async function ask(options: Partial<DeleteOptions> = {}, phone = false) {
  const page = await setUpSurfaces({ phone });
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

  it('stays open when it fails, says so, and can be tried again', async () => {
    const run = vi.fn().mockRejectedValueOnce(new Error('no')).mockResolvedValueOnce(undefined);
    const { ref } = await ask({ run });

    deleteButton().click();
    await settle();
    expect(find('[role="alert"]').textContent).toContain('Nothing was deleted');

    deleteButton().click();
    await expect(ref.closed).resolves.toBe(true);
  });

  it('counts as failed after 15 s without an answer', async () => {
    await ask({ run: () => new Promise(() => undefined) });
    vi.useFakeTimers();

    deleteButton().click();
    await vi.advanceTimersByTimeAsync(14_999);
    TestBed.tick();
    expect(document.querySelector('[role="alert"]')).toBeNull();

    await vi.advanceTimersByTimeAsync(1);
    TestBed.tick();
    expect(find('[role="alert"]').textContent).toContain('Nothing was deleted');
  });
});
