import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { throwError } from 'rxjs';

import { PendingSaves } from '../../../core/saves/pending-saves';
import { SaveOutcomes } from '../../../core/saves/save-outcomes';
import { FakeLookUps, NO_CONNECTION } from '../../../core/saves/save-testing';
import { FORM_SURFACES } from '../../../shared/ui/forms';
import { Surfaces } from '../../../shared/ui/surface';
import {
  cleanUpPage,
  openPanes,
  press,
  setUpSurfaces,
  settle,
} from '../../../shared/ui/surface/surface-testing';
import { openKeepDialog } from './keep-dialog';
import { SavedPrints } from './saved-prints';

const URL = '/api/v1/ai/saved-prints';

const lostReply = { status: 0, statusText: '' };

let lookUps: FakeLookUps;

async function setUp() {
  lookUps = new FakeLookUps();

  TestBed.configureTestingModule({
    providers: [provideHttpClient(), provideHttpClientTesting()],
  });

  const page = await setUpSurfaces({
    providers: [
      { provide: SaveOutcomes, useValue: lookUps },
      // As in app.config.ts: the date field of the dialog opens its calendar with it.
      { provide: FORM_SURFACES, useExisting: Surfaces },
    ],
  });

  return { ...page, http: TestBed.inject(HttpTestingController) };
}

async function openRow() {
  const page = await setUp();
  const fixture = TestBed.createComponent(SavedPrints);
  const element: HTMLElement = fixture.nativeElement;

  await settle();

  return { ...page, element };
}

const button = (text: string) =>
  [...document.querySelectorAll<HTMLButtonElement>('.cdk-overlay-pane button')].find(
    (one) => one.textContent!.trim() === text,
  );

/** The look-up says that the server stored it. */
async function checkAgain(): Promise<void> {
  lookUps.answer = { state: 'done', result: null, problem: null };
  button('Check again')!.click();
  await TestBed.inject(PendingSaves).lookUpNow();
  await settle();
}

describe('the row Save pictures of my next print', () => {
  afterEach(() => cleanUpPage());

  it('links to Storage after saving stops for lack of space', async () => {
    const { element, http } = await openRow();

    http.expectOne(URL).flush({
      blocked_by: 'disk_full',
      items: [
        {
          id: 'saved-print',
          state: 'disk_full',
          name: 'Test clip',
          last_day: '2026-01-31',
          pictures: 2,
          size_bytes: 10_000,
          in_trial: 0,
        },
      ],
    });
    await settle();

    expect(element.querySelector('a[href="/storage"]')?.textContent?.trim()).toBe('Storage');
  });

  it('never says Off while it is not known', async () => {
    const { element, http } = await openRow();

    expect(element.textContent).not.toContain('Off.');

    http.expectOne(URL).flush(null, { status: 500, statusText: 'Server error' });
    await settle();

    expect(element.textContent).toContain('Didn’t load');
    expect(element.textContent).toContain('Try again');
    expect(element.textContent).not.toContain('Off.');
    expect(element.querySelector('[role="switch"]')).toBeNull();
  });

  it('looks up a save whose reply was lost, and sends it only once', async () => {
    const { element, http } = await openRow();

    http.expectOne(URL).flush({ items: [], blocked_by: null });
    await settle();
    element.querySelector<HTMLButtonElement>('[role="switch"]')!.click();
    await settle();

    button('Save its pictures')!.click();
    await settle();
    http.expectOne(URL).error(new ProgressEvent('error'), lostReply);
    await settle();

    expect(document.body.textContent).toContain('No answer. It may have worked.');
    expect(button('Save its pictures')).toBeUndefined();
    expect(button('Close')).toBeDefined();
    expect(document.querySelector('.cdk-overlay-pane input')!.closest('[inert]')).not.toBeNull();

    await checkAgain();

    expect(openPanes()).toHaveLength(0);
    http.expectOne(URL).flush({ items: [], blocked_by: null });
  });

  it('closes without a question after a lost reply, also with a changed size', async () => {
    const { element, http } = await openRow();

    http.expectOne(URL).flush({ items: [], blocked_by: null });
    await settle();
    element.querySelector<HTMLButtonElement>('[role="switch"]')!.click();
    await settle();

    const size = document.querySelector<HTMLInputElement>('.cdk-overlay-pane input')!;

    size.value = '200';
    size.dispatchEvent(new Event('input'));
    button('Save its pictures')!.click();
    await settle();
    http.expectOne(URL).error(new ProgressEvent('error'), lostReply);
    await settle();

    press('Escape');
    await settle();

    expect(openPanes()).toHaveLength(0);
  });
});

describe('the dialog that keeps pictures', () => {
  afterEach(() => cleanUpPage());

  it('looks up a lost reply to Delete and save instead of sending it again', async () => {
    const { opener } = await setUp();
    let sends = 0;
    const done = vi.fn();

    openKeepDialog(
      TestBed.inject(Surfaces),
      {
        title: 'Keep pictures with an alert',
        current: 7,
        choices: [
          { value: 1, text: '1 day' },
          { value: 7, text: '7 days' },
        ],
        goes: async () => 2,
        send: () => {
          sends += 1;

          return throwError(() => NO_CONNECTION);
        },
        done,
      },
      opener,
    );
    await settle();

    document.querySelectorAll<HTMLInputElement>('.cdk-overlay-pane input')[0].click();
    await settle();
    button('Save')!.click();
    await settle();
    button('Delete and save')!.click();
    await settle();

    expect(button('Delete and save')).toBeUndefined();

    await checkAgain();

    expect(sends).toBe(1);
    expect(done).toHaveBeenCalled();
    expect(openPanes()).toHaveLength(0);
  });
});
