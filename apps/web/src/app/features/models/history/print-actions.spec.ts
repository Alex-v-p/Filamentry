import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { forgetKeptSaves } from '../../../core/saves/save-testing';
import { Toasts } from '../../../shared/ui/toast';
import type { FitAnswer } from '../data/model-types';
import {
  DETAIL_URL,
  PAGE_URL,
  button,
  detailOf,
  loseAnswer,
  openStore,
  pageOf,
  press,
  revisionOf,
  settle,
} from '../testing/model-testing';
import { historyRows } from './history-values';
import { PrintActions, canRemove } from './print-actions';
import { openOnePrint } from './print-drawer';

const ATTEMPT_URL = '/api/v1/printer/attempts/one';

const REMOVE_URL = `${ATTEMPT_URL}/remove`;

const RECORD_URL = '/api/v1/printer/prints/one';

const PRINT = {
  attempt_id: 'one',
  outcome: 'success',
  finished_at: '2026-01-12T19:15:00Z',
  copies: 1,
  copies_good: 1,
  copies_failed: 0,
  material: 'PETG',
  colour_name: 'Black',
  grams: '12.700',
  plate_grams: null,
  duration_s: null,
  notes: null,
  simulated: false,
};

const FIT = { verdict: 'fit_confirmed', attempt_id: 'one', reasons: [] } as unknown as FitAnswer;

afterEach(() => {
  forgetKeptSaves();
  vi.restoreAllMocks();
  document.body.replaceChildren();
});

describe('removing a print', () => {
  async function askToRemove() {
    const page = pageOf({}, [revisionOf('b', { fit: FIT })]);
    const opened = await openStore(page, detailOf([PRINT]));
    const success = vi.spyOn(TestBed.inject(Toasts), 'success');
    const [row] = historyRows(opened.store.detail.data()!);

    void TestBed.inject(PrintActions).remove(opened.store, row, document.body);
    await settle();

    /** The print is read first, for its version. */
    const confirm = async (version = 3) => {
      await press(opened.element(), 'Remove print');
      await opened.answer(ATTEMPT_URL, { id: 'one', version, origin: 'manual' });
    };

    return { ...opened, success, confirm };
  }

  it('says what becomes of the fit result, and does nothing on "Keep print"', async () => {
    const { element, http } = await askToRemove();

    expect(element().textContent).toContain('Revision b goes back to “Not checked”');

    await press(element(), 'Keep print');
    http.expectNone(REMOVE_URL);
  });

  it('removes it, reads the page again and can put it back', async () => {
    const { answer, confirm, request, success } = await askToRemove();

    await confirm();

    const removal = request(REMOVE_URL, 'POST');

    expect(removal.request.body).toEqual({ version: 3 });
    removal.flush({ id: 'one', version: 4 });
    await settle();
    await answer(PAGE_URL, pageOf());
    await answer(DETAIL_URL, detailOf());

    const undo = success.mock.calls[0][1]!.action!;

    void undo.run();
    await settle();
    await answer(ATTEMPT_URL, { id: 'one', version: 4, origin: 'manual' });

    expect(request(`${ATTEMPT_URL}/put-back`, 'POST').request.body).toEqual({ version: 4 });
  });

  it('says nothing is known without an answer, and offers Undo once it turns out to be gone', async () => {
    const { confirm, element, lookUp, request, success } = await askToRemove();

    await confirm();
    loseAnswer(request(REMOVE_URL, 'POST'));
    await settle();

    expect(element().textContent).toContain('It may have worked');
    expect(success).not.toHaveBeenCalled();

    await lookUp({ state: 'done', result: { id: 'one' } });

    expect(success.mock.calls[0][1]!.action!.label).toBe('Undo');
  });

  it('is only for prints that were logged by hand', () => {
    expect(canRemove({ origin: 'manual' })).toBe(true);
    expect(canRemove({ origin: 'observed' })).toBe(false);
    expect(canRemove({ origin: 'imported' })).toBe(false);
  });
});

describe('the drawer of one print', () => {
  it('says that the prints did not load, instead of loading for ever', async () => {
    const opened = await openStore(pageOf(), detailOf([PRINT]));
    const problem = signal({ status: 500 });
    const reload = vi.fn();
    const store = { ...opened.store, detail: { data: signal(undefined), problem, reload } };

    openOnePrint(opened.surfaces, { store: store as never, printId: 'one' });
    await settle();

    expect(opened.element().textContent).toContain('didn’t load');
    expect(button(opened.element(), 'Change print result')).toBeUndefined();

    await press(opened.element(), 'Try again');
    expect(reload).toHaveBeenCalledOnce();
  });

  it('offers Confirm print on an unconfirmed print and in its menu', async () => {
    const { answer, close, element, store, surfaces } = await openStore(
      pageOf(),
      detailOf([{ ...PRINT, outcome: 'unknown' }]),
    );
    const [row] = historyRows(store.detail.data()!);

    openOnePrint(surfaces, { store, printId: 'one' });
    await settle();
    expect(button(element(), 'Confirm print')).toBeDefined();
    close();
    await settle();

    void TestBed.inject(PrintActions).openMenu(store, row, document.body);
    await answer(ATTEMPT_URL, { id: 'one', version: 1, origin: 'observed' });

    const actions = [...document.querySelectorAll('[role="menuitem"]')];
    expect(actions.map((action) => action.textContent?.trim())).toContain('Confirm print');
  });

  it('offers to remove a print that was logged by hand, and shows its photo', async () => {
    const { answer, element, store, surfaces } = await openStore(pageOf(), detailOf([PRINT]));

    openOnePrint(surfaces, { store, printId: 'one' });
    await settle();
    expect(button(element(), 'Remove from history')).toBeUndefined();

    const attempt = { id: 'one', version: 1, origin: 'manual', has_photo: true };

    await answer(RECORD_URL, { attempt, cost: '0.279', cost_is_minimum: false });

    expect(button(element(), 'Remove from history')).toBeDefined();
    expect(button(element(), 'Change print result')).toBeDefined();
    const photo = element().querySelector('img')!;

    expect(photo.getAttribute('src')).toBe(`${ATTEMPT_URL}/photo#1`);

    photo.dispatchEvent(new Event('error'));
    await settle();

    expect(element().querySelector('img')).toBeNull();
    expect(element().textContent).toContain('Photo saved. No preview available.');
  });
});
