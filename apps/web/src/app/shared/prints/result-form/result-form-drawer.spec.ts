import {
  PRINT,
  attempt,
  button,
  confirm,
  element,
  facts,
  gramsField,
  http,
  openInDrawer,
  outcomes,
  press,
  saves,
  setUpResultForm,
  settle,
  type,
} from './result-form-testing';

setUpResultForm();

function count(text: string): number {
  return element.textContent!.split(text).length - 1;
}

for (const { form, isPhone, back } of [
  { form: 'drawer', isPhone: false, back: 'Close' },
  { form: 'page on a phone', isPhone: true, back: 'Back' },
]) {
  it(`has one title and asks one question before a ${form} closes`, async () => {
    await openInDrawer(confirm, isPhone);

    expect(element.querySelectorAll('[role="dialog"]')).toHaveLength(1);
    expect(element.querySelectorAll('[data-surface-title]')).toHaveLength(1);
    expect(element.querySelectorAll(`[aria-label="${back}"]`)).toHaveLength(1);

    await type('9');
    element.querySelector<HTMLElement>(`[aria-label="${back}"]`)!.click();
    await settle();

    expect(count('Leave without saving?')).toBe(1);
    expect(count('Your result for Test clip isn’t saved.')).toBe(1);
    expect(element.querySelectorAll('[data-surface-keep]')).toHaveLength(1);

    await press('Keep editing');
    expect(gramsField().value).toBe('9');

    element.querySelector<HTMLElement>(`[aria-label="${back}"]`)!.click();
    await settle();
    await press('Discard changes');
    expect(outcomes).toEqual([{ kind: 'later' }]);
  });
}

/**
 * The body scrolls and the buttons stay in view only when the frame is as high as the window. One
 * box in between without a height makes it as high as its content.
 */
for (const isPhone of [false, true]) {
  it(`passes the height of the window on to its frame, on a phone: ${isPhone}`, async () => {
    await openInDrawer({ use: 'change', printId: 'print' }, isPhone);

    const frame = element.querySelector('app-surface-frame')!;
    const between: Element[] = [];

    for (let box = frame.parentElement!; box !== element; box = box.parentElement!) {
      between.push(box);
    }

    const withoutHeight = between.filter(
      ({ localName, classList }) =>
        localName !== 'app-result-form-drawer' &&
        !classList.contains('contents') &&
        !classList.contains('h-full'),
    );

    expect(frame.classList).toContain('h-full');
    expect(between.map(({ localName }) => localName)).toContain('app-print-result-form');
    expect(withoutHeight.map(({ localName }) => localName)).toEqual([]);
  });
}

it('asks about a merge in place of the drawer’s buttons', async () => {
  const shown = facts({
    same_print: {
      kind: 'by_hand',
      other_attempt_id: 'first',
      other_name: 'first',
      other_started_at: null,
      other_ended_by: null,
      other_is_counted: false,
      runs: 'ended',
    },
  });

  await openInDrawer(confirm, false, shown);
  http.expectOne('/api/v1/printer/attempts/first').flush({ ...attempt, id: 'first' });
  await type('9');
  await press('Merge them');

  expect(element.querySelectorAll('[role="dialog"]')).toHaveLength(1);
  expect(count('Leave without saving?')).toBe(1);
  expect(count('Merging doesn’t keep it.')).toBe(1);
  expect(button('Primary action')).toBeUndefined();

  await press('Keep editing');
  expect(button('Primary action')).toBeDefined();
  http.expectNone(`${PRINT}/merge`);

  await press('Merge them');
  await press('Discard changes');
  http.expectOne(`${PRINT}/merge`).flush({ ...attempt, end: 'ended', undo_id: 'undo' });
  await settle();

  expect(outcomes).toMatchObject([{ kind: 'merged' }]);
});

it('closes at once when nothing was changed', async () => {
  await openInDrawer(confirm);
  await press('Later');

  expect(outcomes).toEqual([{ kind: 'later' }]);
});

it('stays open while it saves, and closes with the result', async () => {
  await openInDrawer({ use: 'change', printId: 'print' });
  await type('9');
  button('Save change').click();
  await settle();
  element.querySelector<HTMLElement>('[aria-label="Close"]')!.click();
  await settle();

  expect(outcomes).toEqual([]);

  // "What this does" is still being worked out, up to 15 s.
  await settle(16_000);

  const [save] = saves();

  save.flush({ ...attempt, owner_result: 'good', settlement_complete: true, undo_id: 'undo' });
  await settle();

  expect(outcomes).toMatchObject([{ kind: 'saved' }]);
});

it('keeps Save as good outside the scrolling fields and messages on a model’s phone log', async () => {
  await openInDrawer({ use: 'log', outsidePlan: true, about: { modelId: 'clip' } }, true);
  http.expectOne('/api/v1/library/models/clip').flush({ name: 'Clip', parts: [] });
  http.expectOne('/api/v1/imports/models/clip/plates').flush({
    plates: Array.from({ length: 10 }, (_, i) => ({ name: 'Clip ' + i, plate_id: String(i) })),
  });
  await settle();

  const body = element.querySelector('[data-surface-content]')!.parentElement!;
  const footer = button('Save as good').closest('[data-surface-buttons]')!;
  expect(body.classList).toContain('overflow-y-auto');
  expect(body.classList).toContain('min-h-0');
  expect(footer.parentElement).toBe(body.parentElement);
  expect(footer.classList).toContain('shrink-0');

  await type('12,,5');
  await press('Save as good');
  expect(body.contains(gramsField())).toBe(true);
  expect(body.textContent).toContain('Enter a number');
  expect(document.activeElement).toBe(gramsField());
});
