import { of, throwError } from 'rxjs';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { ApiProblem } from '../../../core/api/problem';
import { forgetKeptSaves } from '../../../core/saves/save-testing';
import { field, openStore, pageOf, press, settle, type } from '../testing/model-testing';
import { askPartChoice, askPlateContents, openPartValues } from './part-dialogs';

describe('part forms', () => {
  afterEach(() => {
    forgetKeptSaves();
    document.body.replaceChildren();
  });

  it('adds the proposed part name and one copy with one tap', async () => {
    const { element, surfaces } = await openStore(pageOf());
    const send = vi.fn(() => of({ id: 'p' }));

    openPartValues(
      surfaces,
      'Add a part',
      {
        modelId: 'm1',
        partId: null,
        values: { name: 'Part 2', quantity: 1, kind: 'needed' },
        button: 'Add part',
        send,
        saved: vi.fn(),
      },
      document.body,
    );
    await settle();
    await press(element(), 'Add part');

    expect(send).toHaveBeenCalledOnce();
    expect(send).toHaveBeenCalledWith(
      { name: 'Part 2', quantity: 1, kind: 'needed' },
      expect.any(String),
    );
  });

  it('keeps the typed part name and explains a duplicate at Add part', async () => {
    const { element, surfaces, isOpen } = await openStore(pageOf());
    const saved = vi.fn();

    openPartValues(
      surfaces,
      'Add a part',
      {
        modelId: 'm1',
        partId: null,
        values: { name: 'Part 2', quantity: 1, kind: 'needed' },
        button: 'Add part',
        send: () =>
          throwError(
            () =>
              new ApiProblem({
                kind: 'problem',
                status: 409,
                code: 'name_taken',
                detail: 'This model already has a part named “Rail”.',
                isAboutKey: true,
              }),
          ),
        saved,
      },
      document.body,
    );
    await settle();
    await type(element(), 'Name', 'Rail');
    await press(element(), 'Add part');

    expect(isOpen()).toBe(true);
    expect(saved).not.toHaveBeenCalled();
    expect(field(element(), 'Name').value).toBe('Rail');
    expect(element().querySelector('app-submit-summary')?.textContent).toContain(
      'already has a part named',
    );
  });

  it('explains a missing merge target and focuses the picker on the first tap', async () => {
    const { element, surfaces } = await openStore(pageOf());

    void askPartChoice(
      surfaces,
      'Merge',
      {
        label: 'Part',
        text: 'Choose where the pieces belong.',
        button: 'Merge',
        choices: [{ value: 'r', text: 'Rail' }],
      },
      document.body,
    );
    await settle();
    await press(element(), 'Merge');

    expect(element().querySelector('app-submit-summary')?.textContent).toContain('Choose a part.');
    expect(document.activeElement).toBe(element().querySelector('[aria-haspopup]'));
  });

  it('explains a plate with no named pieces on the first save press', async () => {
    const { element, surfaces, isOpen } = await openStore(pageOf());

    void askPlateContents(
      surfaces,
      {
        plateName: 'plate 2',
        record: {
          rows: [{ partId: 'p', revisionId: null, name: 'Rail', copies: 0 }],
          unrecognised: 1,
          version: 1,
        },
        send: vi.fn(),
        readLatest: vi.fn(),
        saved: vi.fn(),
      },
      document.body,
    );
    await settle();
    await press(element(), 'Save');

    expect(isOpen()).toBe(true);
    expect(element().querySelector('app-submit-summary')?.textContent).toContain(
      'Enter at least one piece on this plate.',
    );
    expect(document.activeElement).toBe(element().querySelector('app-stepper-field input'));
  });
});
