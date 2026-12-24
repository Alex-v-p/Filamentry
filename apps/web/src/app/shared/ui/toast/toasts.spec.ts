import { LiveAnnouncer } from '@angular/cdk/a11y';
import { Component, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';

import { PageHold } from '../../../core/auth/page-hold';
import type { SessionState } from '../../../core/auth/session-store';
import { rememberPlace } from '../surface/focus-return';
import { TestText, cleanUpPage, openPanes, press, setUpSurfaces } from '../surface/surface-testing';
import { Surfaces } from '../surface/surfaces';
import { ToastOptions } from './toast-types';
import { Toasts } from './toasts';

@Component({ selector: 'app-test-page', template: '' })
class TestPage {}

async function setUp() {
  const page = await setUpSurfaces({ routes: [{ path: 'spools', component: TestPage }] });

  vi.useFakeTimers();

  return { ...page, toasts: TestBed.inject(Toasts) };
}

function shown(): string {
  TestBed.tick();

  return document.querySelector('app-toast span')?.textContent ?? '';
}

function button(label: string): HTMLElement {
  TestBed.tick();

  return [...document.querySelectorAll<HTMLElement>('app-toast button')].find(
    (one) => one.textContent?.trim() === label || one.getAttribute('aria-label') === label,
  )!;
}

const undo = () => ({ action: { label: 'Undo', run: vi.fn() } });

function hideTab(isHidden: boolean): void {
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(isHidden);
  document.dispatchEvent(new Event('visibilitychange'));
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
  cleanUpPage();
});

describe('how long a toast stays', () => {
  it('5 s, 10 s with an action, and an error until it is closed', async () => {
    const { toasts } = await setUp();

    toasts.success('Link copied');
    vi.advanceTimersByTime(4_999);
    expect(shown()).toBe('Link copied');
    vi.advanceTimersByTime(1);
    expect(shown()).toBe('');

    toasts.success('Fan guard archived', undo());
    vi.advanceTimersByTime(9_999);
    expect(shown()).toBe('Fan guard archived');
    vi.advanceTimersByTime(1);
    expect(shown()).toBe('');

    toasts.error('Fan guard isn’t archived.');
    vi.advanceTimersByTime(600_000);
    expect(shown()).toBe('Fan guard isn’t archived.');
    button('Close').click();
    expect(shown()).toBe('');
  });

  it.each([
    ['the pointer is on it', 'pointerenter', 'pointerleave'],
    ['the focus is on it', 'focusin', 'focusout'],
  ])('the time stops while %s', async (_, start, stop) => {
    const { toasts } = await setUp();

    toasts.success('Link copied');
    shown();
    vi.advanceTimersByTime(3_000);

    const view = document.querySelector('app-toast')!;

    view.dispatchEvent(new Event(start));
    vi.advanceTimersByTime(60_000);
    expect(shown()).toBe('Link copied');

    view.dispatchEvent(new Event(stop));
    vi.advanceTimersByTime(1_999);
    expect(shown()).toBe('Link copied');
    vi.advanceTimersByTime(1);
    expect(shown()).toBe('');
  });

  it('the time stops while the tab is hidden', async () => {
    const { toasts } = await setUp();

    toasts.success('Link copied');
    vi.advanceTimersByTime(1_000);
    hideTab(true);
    vi.advanceTimersByTime(60_000);
    hideTab(false);

    vi.advanceTimersByTime(3_999);
    expect(shown()).toBe('Link copied');
    vi.advanceTimersByTime(1);
    expect(shown()).toBe('');
  });
});

describe('one toast at a time', () => {
  it('a new one replaces the old and gets its full time', async () => {
    const { toasts } = await setUp();

    toasts.success('First');
    vi.advanceTimersByTime(4_000);
    toasts.success('Second');
    vi.advanceTimersByTime(4_000);

    expect(shown()).toBe('Second');
  });

  it('a success waits for an error, the newest one counts, and then has its full time', async () => {
    const { toasts } = await setUp();

    toasts.error('Broken');
    toasts.success('First');
    toasts.success('Second');
    vi.advanceTimersByTime(60_000);
    expect(shown()).toBe('Broken');

    button('Close').click();
    vi.advanceTimersByTime(4_999);
    expect(shown()).toBe('Second');
    vi.advanceTimersByTime(1);
    expect(shown()).toBe('');
  });

  it('a success waits at most 60 s, and its time for Undo starts when it shows', async () => {
    const { toasts } = await setUp();

    toasts.error('Broken');
    toasts.success('Fan guard archived', undo());
    vi.advanceTimersByTime(59_000);
    button('Close').click();
    vi.advanceTimersByTime(9_999);
    expect(shown()).toBe('Fan guard archived');

    toasts.error('Broken again');
    toasts.success('Too old');
    vi.advanceTimersByTime(60_001);
    button('Close').click();
    expect(shown()).toBe('');
  });

  it('"No answer" stays for a success, and goes for a newer error or its own result', async () => {
    const { toasts } = await setUp();
    const first = toasts.noAnswer('No answer about A.');

    toasts.success('B archived');
    vi.advanceTimersByTime(600_000);
    expect(shown()).toBe('No answer about A.');

    toasts.success('A archived', { inPlaceOf: first });
    expect(shown()).toBe('A archived');

    toasts.noAnswer('No answer about C.');
    toasts.error('Broken');
    expect(shown()).toBe('Broken');
  });

  it('an action that stays open runs once at a time', async () => {
    const { toasts } = await setUp();
    let finish!: () => void;
    const run = vi.fn(() => new Promise<void>((resolve) => (finish = resolve)));

    toasts.noAnswer('No answer.', { action: { label: 'Check again', staysOpen: true, run } });
    button('Check again').click();
    button('Check again').click();
    expect(run).toHaveBeenCalledOnce();
    expect(shown()).toBe('No answer.');

    finish();
    await vi.advanceTimersByTimeAsync(0);
    button('Check again').click();
    expect(run).toHaveBeenCalledTimes(2);
  });

  it('an error replaces an error', async () => {
    const { toasts } = await setUp();

    toasts.error('First');
    toasts.error('Second');

    expect(shown()).toBe('Second');
  });
});

describe('a toast and the rest of the page', () => {
  it('runs its action once and is gone', async () => {
    const { toasts } = await setUp();
    const options = undo();

    toasts.success('Fan guard archived', options);
    button('Undo').click();

    expect(options.action.run).toHaveBeenCalledOnce();
    expect(shown()).toBe('');
  });

  it('takes no focus, ignores Escape and clicks elsewhere, and stays on another page', async () => {
    const { toasts, opener } = await setUp();

    opener.focus();
    toasts.success('Link copied');
    shown();
    expect(document.activeElement).toBe(opener);

    press('Escape');
    document.body.click();

    const arrived = TestBed.inject(Router).navigateByUrl('/spools');

    await vi.advanceTimersByTimeAsync(10);
    await arrived;
    expect(shown()).toBe('Link copied');
  });

  it('closes with Escape when the focus is inside and goes to the item it was about', async () => {
    const { toasts, opener } = await setUp();

    toasts.success('Fan guard archived', { ...undo(), about: opener });
    button('Undo').focus();
    press('Escape');

    expect(shown()).toBe('');
    expect(document.activeElement).toBe(opener);
  });

  it('goes to the title when there is no item', async () => {
    const { toasts, page } = await setUp();

    toasts.success('Fan guard archived', undo());
    button('Undo').focus();
    press('Escape');

    expect(document.activeElement).toBe(page.querySelector('h1'));
  });

  describe('about a row that is gone', () => {
    async function archiveSecond(remember: (button: HTMLElement) => ToastOptions['about']) {
      const { toasts, page } = await setUp();

      page.insertAdjacentHTML(
        'beforeend',
        `<h2>Prints</h2>
        <ul><li><button>a1</button></li><li><button>b1</button></li><li><button>c1</button></li></ul>`,
      );

      const row = page.querySelectorAll('li')[1];
      const about = remember(row.querySelector('button')!);

      return { toasts, row, about };
    }

    const closeFromInside = () => {
      button('Undo').focus();
      press('Escape');
    };

    it('goes to the row beside it when it left in the same turn', async () => {
      const { toasts, row, about } = await archiveSecond((control) => control);

      toasts.success('b1 archived', { ...undo(), about });
      row.remove();
      closeFromInside();

      expect(document.activeElement?.textContent).toBe('c1');
    });

    it('goes there too for a place that was remembered before', async () => {
      const { toasts, row, about } = await archiveSecond(rememberPlace);

      row.remove();
      toasts.success('b1 archived', { ...undo(), about });
      closeFromInside();

      expect(document.activeElement?.textContent).toBe('c1');
    });
  });

  it('replaced while the focus is on its button, gives the focus back and lets the time run', async () => {
    const { toasts, opener } = await setUp();

    toasts.success('Fan guard archived', { ...undo(), about: opener });
    button('Undo').focus();
    toasts.success('Reading files is done');
    expect(shown()).toBe('Reading files is done');
    expect(document.activeElement).toBe(opener);

    vi.advanceTimersByTime(5_000);
    expect(shown()).toBe('');
  });

  it('stays usable above a dialog without closing it', async () => {
    const { toasts, opener } = await setUp();
    const options = undo();

    toasts.success('Fan guard archived', options);
    TestBed.inject(Surfaces).open(TestText, { kind: 'dialog', title: 'New', origin: opener });
    TestBed.tick();

    expect(button('Undo').closest('[inert]')).toBeNull();

    button('Undo').click();
    expect(options.action.run).toHaveBeenCalledOnce();
    expect(openPanes()).toHaveLength(1);
  });

  it('is read out politely, a failure at once', async () => {
    const { toasts } = await setUp();
    const announce = vi.spyOn(TestBed.inject(LiveAnnouncer), 'announce').mockResolvedValue();

    toasts.success('Link copied');
    toasts.error('Couldn’t undo this.');

    expect(announce.mock.calls.map(([, politeness]) => politeness)).toEqual([
      'polite',
      'assertive',
    ]);
  });
});

describe('after a sign-out', () => {
  const announced = () => document.querySelector('.cdk-live-announcer-element')!.textContent;

  it.each([
    ['was already read out', 200],
    ['is still on its way', 0],
  ])('the hidden text is emptied of what %s', async (_, afterMs) => {
    const session = signal<SessionState>('signed_in');

    await setUpSurfaces({ session });
    vi.useFakeTimers();

    TestBed.inject(Toasts).error('Black E isn’t saved.');
    vi.advanceTimersByTime(afterMs);

    // Also a sign-out in another tab: this one only sees the session state change.
    session.set('signed_out');
    TestBed.tick();
    vi.advanceTimersByTime(200);

    expect(announced()).toBe('');
  });

  async function setUpSignedIn() {
    const session = signal<SessionState>('signed_in');

    await setUpSurfaces({ session });
    vi.useFakeTimers();

    return { session, toasts: TestBed.inject(Toasts) };
  }

  it('neither the toast in view nor the success behind it shows again', async () => {
    const { session, toasts } = await setUpSignedIn();

    toasts.noAnswer('No answer about Black E.');
    toasts.success('Black E added');

    session.set('signed_out');

    expect(shown()).toBe('');
    vi.advanceTimersByTime(60_000);
    expect(shown()).toBe('');
    expect(announced()).toBe('');
  });

  it('a held page keeps its toasts until what was typed is let go', async () => {
    const { session, toasts } = await setUpSignedIn();
    const hold = TestBed.inject(PageHold);

    hold.keepWhen(() => true);
    hold.holdIfNeeded();
    toasts.error('Black E isn’t saved.');

    session.set('signed_out');
    expect(shown()).toBe('Black E isn’t saved.');

    hold.release();
    expect(shown()).toBe('');
  });
});
