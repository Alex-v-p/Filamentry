import { TestBed } from '@angular/core/testing';

import { SessionStore } from '../auth/session-store';
import { alertBadge } from './alerts-bell';
import { jobLine } from './job-line';
import { bannerFor } from './page-banner';
import { SignOut } from './sign-out';

describe('alertBadge', () => {
  it('shows no number for none or unknown, and 9+ above nine', () => {
    expect([null, 0, 1, 9, 10].map(alertBadge)).toEqual([null, null, '1', '9', '9+']);
  });
});

describe('bannerFor', () => {
  it('shows only the first of not reachable and not private', () => {
    expect(bannerFor('offline', true)).toBe('unreachable');
    expect(bannerFor('back', true)).toBe('back-online');
    expect(bannerFor('online', true)).toBe('not-private');
    expect(bannerFor('online', false)).toBeNull();
  });
});

describe('jobLine', () => {
  const job = { label: 'Reading files', percent: 62, path: '/folders', pageName: 'Folders' };

  it('names one job, and counts several', () => {
    expect(jobLine([])).toBeNull();
    expect(jobLine([job])?.title).toBe('Reading files, 62 %');
    expect(jobLine([{ ...job, percent: null }])?.title).toBe('Reading files, progress unknown');
    expect(jobLine([job, job])).toMatchObject({ title: '2 jobs running', path: '/activity' });
  });
});

describe('SignOut', () => {
  const session = { signOut: vi.fn() };

  beforeEach(() => {
    session.signOut.mockReset();
    TestBed.configureTestingModule({ providers: [{ provide: SessionStore, useValue: session }] });
  });

  it('stays signed in when a page with changes says so', async () => {
    const signOut = TestBed.inject(SignOut);

    signOut.askFirst(() => Promise.resolve(false));
    await signOut.run();

    expect(session.signOut).not.toHaveBeenCalled();
  });

  it('reports a sign-out without an answer', async () => {
    const signOut = TestBed.inject(SignOut);

    session.signOut.mockRejectedValue(new Error('unreachable'));
    await signOut.run();

    expect(signOut.failed()).toBe(true);
  });
});
