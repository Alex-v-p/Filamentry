import { afterEach, describe, expect, it } from 'vitest';

import { forgetKeptSaves } from '../../../core/saves/save-testing';
import type { FitAnswer } from '../data/model-types';
import {
  PAGE_URL,
  button,
  choose,
  field,
  openStore,
  pageOf,
  press,
  refuse,
  revisionOf,
  settle,
  type,
} from '../testing/model-testing';
import { openFit } from './fit-drawer';

const SAVE_URL = '/api/v1/library/revisions/a/fit';

async function openFitOfA(revisions = [revisionOf('b', { status: 'fits' }), revisionOf('a')]) {
  const opened = await openStore(pageOf({}, revisions));

  openFit(opened.surfaces, { store: opened.store, revisionId: 'a' });
  await settle();

  return opened;
}

describe('"Did it fit?"', () => {
  afterEach(() => {
    forgetKeptSaves();
    document.body.replaceChildren();
  });

  it('explains a missing result in one tap and focuses the result choices', async () => {
    const { element, http } = await openFitOfA();

    await press(element(), 'Save result');

    expect(element().querySelector('app-submit-summary')?.textContent).toContain(
      'Choose a result, or choose Not checked.',
    );
    expect(element().querySelector('app-segmented-field')?.contains(document.activeElement)).toBe(
      true,
    );
    http.expectNone(SAVE_URL);
  });

  it('keeps the note and the sizes when the page is read again', async () => {
    const { element, readAgain } = await openFitOfA();

    await press(element(), 'Fits');
    await type(element(), 'Note', 'Snug');
    await type(element(), 'Width', '25.1');
    await readAgain(pageOf({}, [revisionOf('b'), revisionOf('a', { version: 2, note: 'Phone' })]));

    expect(field(element(), 'Note').value).toBe('Snug');
    expect(field(element(), 'Width').value).toBe('25.1');
  });

  it('leaves the revision in use alone unless the box is ticked', async () => {
    const { element, request } = await openFitOfA();

    await press(element(), 'Fits');
    await press(element(), 'Save result');

    expect(request(SAVE_URL, 'PUT').request.body).toMatchObject({
      verdict: 'fit_confirmed',
      use_now: false,
    });
  });

  it('sends the ticked box', async () => {
    const { element, request } = await openFitOfA();

    await press(element(), 'Fits');
    await choose(element(), 'Use revision a from now on');
    await press(element(), 'Save result');

    expect(request(SAVE_URL, 'PUT').request.body.use_now).toBe(true);
  });

  it('asks in words when another device gave another result', async () => {
    const { element, answer, http, request } = await openFitOfA();
    const fit = { verdict: 'poor_fit', attempt_id: null, reasons: [], noted_on: '2026-01-12' };

    await press(element(), 'Fits');
    await press(element(), 'Save result');
    refuse(request(SAVE_URL, 'PUT'), 'changed_elsewhere');
    await settle();
    await answer(
      PAGE_URL,
      pageOf({}, [
        revisionOf('b', { status: 'fits' }),
        revisionOf('a', { version: 2, fit: fit as unknown as FitAnswer }),
      ]),
    );

    expect(element().textContent).toContain('Poor fit');
    expect(element().textContent).not.toContain('poor_fit');
    http.expectNone({ url: SAVE_URL, method: 'PUT' });
  });

  it('never ticks "Use from now on" by itself when it saves over a newer version', async () => {
    const { element, answer, request } = await openFitOfA();

    await press(element(), 'Fits');
    await press(element(), 'Save result');
    refuse(request(SAVE_URL, 'PUT'), 'changed_elsewhere');
    await settle();
    // Meanwhile no other revision fits any more, which would tick the box of a new form.
    await answer(PAGE_URL, pageOf({}, [revisionOf('b'), revisionOf('a', { version: 2 })]));

    expect(request(SAVE_URL, 'PUT').request.body).toMatchObject({ version: 2, use_now: false });
  });

  it('keeps the text of "Something else" that was stored elsewhere', async () => {
    const fit = {
      verdict: 'poor_fit',
      attempt_id: null,
      reasons: ['something_else'],
      other_reason: 'Warped at the rim',
      noted_on: '2026-01-12',
    } as unknown as FitAnswer;
    const { element, request } = await openFitOfA([revisionOf('b'), revisionOf('a', { fit })]);

    await type(element(), 'Note', 'Snug');
    await press(element(), 'Save result');

    expect(request(SAVE_URL, 'PUT').request.body.other_reason).toBe('Warped at the rim');
  });

  it.each(['the revision', 'the model'])('keeps the typed text when %s is gone', async (what) => {
    const { element, findDeleted, readAgain } = await openFitOfA();

    await press(element(), 'Fits');
    await type(element(), 'Note', 'Snug');
    await (what === 'the model' ? findDeleted() : readAgain(pageOf({}, [revisionOf('b')])));

    expect(field(element(), 'Note').value).toBe('Snug');
    expect(button(element(), 'Copy my text')).toBeDefined();
  });

  it('saves "Not checked" with a size left behind that is wrong', async () => {
    const { element, request } = await openFitOfA();

    await press(element(), 'Fits');
    await type(element(), 'Width', '0');
    await press(element(), 'Not checked');
    await press(element(), 'Save result');

    expect(request(SAVE_URL, 'PUT').request.body.verdict).toBe('untested');
  });
});
