import { TestBed } from '@angular/core/testing';

import { ApiProblem } from '../api/problem';
import { UnsavedChanges } from '../../shared/ui/surface';
import { Toasts } from '../../shared/ui/toast';
import { SessionStore } from '../auth/session-store';
import { PendingSaves } from '../saves/pending-saves';
import { alertBadge, alertsLabel, alertsTooltip } from './alerts-bell';
import { jobLine } from './job-line';
import { bannerFor } from './shell-banner';
import { SURFACE_OPENER } from './shell-sources';
import { SignOut } from './sign-out';

describe('alertBadge', () => {
  it('asks when unknown, shows no number for none, and 9+ above nine', () => {
    expect(alertBadge(null, true)).toBeNull();
    expect([null, 0, 1, 9, 10].map((count) => alertBadge(count))).toEqual([
      '?',
      null,
      '1',
      '9',
      '9+',
    ]);
  });

  it('names an unknown number, and a failure that is muted', () => {
    expect(alertsLabel(null, 0)).toBe('Alerts, number unknown');
    expect(alertsLabel(0, 1)).toBe('Alerts, 1 failure while muted');
  });

  it('explains an unknown number in the tooltip too', () => {
    expect(alertsTooltip(null, 0)).toBe('Alerts, number unknown');
    expect(alertsTooltip(3, 0)).toBe('Alerts');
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
  const toasts = { error: vi.fn(), noAnswer: vi.fn() };
  const unsaved = { sentence: vi.fn(), discardAll: vi.fn() };
  const pendingSaves = { hasAny: vi.fn(), discardAll: vi.fn() };
  const surfaces = { open: vi.fn() };

  /** What the owner answers to the question. */
  const answerQuestion = (signOutAnyway: true | undefined) =>
    surfaces.open.mockReturnValue({ closed: Promise.resolve(signOutAnyway) });

  beforeEach(() => {
    vi.resetAllMocks();
    TestBed.configureTestingModule({
      providers: [
        { provide: SessionStore, useValue: session },
        { provide: Toasts, useValue: toasts },
        { provide: UnsavedChanges, useValue: unsaved },
        { provide: PendingSaves, useValue: pendingSaves },
        { provide: SURFACE_OPENER, useValue: surfaces },
      ],
    });
    unsaved.sentence.mockReturnValue(null);
    pendingSaves.hasAny.mockReturnValue(false);
  });

  it('signs out without a question when nothing would be lost', async () => {
    await TestBed.inject(SignOut).run();

    expect(surfaces.open).not.toHaveBeenCalled();
    expect(session.signOut).toHaveBeenCalled();
  });

  it('asks about changes on the page, and stays when told to', async () => {
    unsaved.sentence.mockReturnValue('You changed a name.');
    answerQuestion(undefined);
    await TestBed.inject(SignOut).run();

    expect(session.signOut).not.toHaveBeenCalled();
    expect(pendingSaves.discardAll).not.toHaveBeenCalled();
  });

  it('asks about saves that have not ended, and drops them after signing out anyway', async () => {
    pendingSaves.hasAny.mockReturnValue(true);
    answerQuestion(true);
    await TestBed.inject(SignOut).run();

    expect(session.signOut).toHaveBeenCalled();
    expect(pendingSaves.discardAll).toHaveBeenCalled();
  });

  it('drops everything when the session had already ended', async () => {
    pendingSaves.hasAny.mockReturnValue(true);
    answerQuestion(true);
    session.signOut.mockRejectedValue(
      new ApiProblem({ kind: 'problem', status: 401, code: 'not_signed_in', detail: 'Test' }),
    );
    await TestBed.inject(SignOut).run();

    expect(unsaved.discardAll).toHaveBeenCalled();
    expect(pendingSaves.discardAll).toHaveBeenCalled();
    expect(toasts.error).not.toHaveBeenCalled();
  });

  it('keeps the changes when signing out fails, as the page stays', async () => {
    unsaved.sentence.mockReturnValue('You changed a name.');
    answerQuestion(true);
    session.signOut.mockRejectedValue(new Error('unreachable'));
    await TestBed.inject(SignOut).run();

    expect(unsaved.discardAll).not.toHaveBeenCalled();
    expect(pendingSaves.discardAll).not.toHaveBeenCalled();
  });

  it('words a refusal differently from no answer, which a server error is too', async () => {
    const failure = (status: number, code: string) =>
      new ApiProblem({ kind: 'problem', status, code, detail: 'Test' });
    const signOut = TestBed.inject(SignOut);

    for (const problem of [failure(429, 'too_many'), failure(500, 'internal_error')]) {
      session.signOut.mockRejectedValueOnce(problem);
      await signOut.run();
    }

    // Each as its own kind of toast, so that no answer never looks like a refusal.
    const refused = toasts.error.mock.calls.map((call) => call[0]);
    const unanswered = toasts.noAnswer.mock.calls.map((call) => call[0]);

    expect(refused).toHaveLength(1);
    expect(unanswered).toEqual([expect.stringContaining('No answer')]);
  });

  it('tries again from the toast', async () => {
    session.signOut.mockRejectedValue(new Error('unreachable'));
    await TestBed.inject(SignOut).run();

    toasts.noAnswer.mock.calls[0][1].action.run();
    await vi.waitFor(() => expect(session.signOut).toHaveBeenCalledTimes(2));
  });
});
