import { TestBed } from '@angular/core/testing';

import { Surfaces } from '../../ui/surface';
import {
  cleanUpPage,
  openPanes,
  press,
  setUpSurfaces,
  settle,
} from '../../ui/surface/surface-testing';
import { openKeepResultDialog } from './keep-result-dialog';

async function open() {
  await setUpSurfaces();

  const ref = openKeepResultDialog(TestBed.inject(Surfaces), {
    choices: [
      { attemptId: 'newer', text: 'Good, 4 g of Black A', detail: 'Saved at 19:52' },
      { attemptId: 'older', text: 'Poor fit, 5 g of Black A', detail: 'Saved at 19:30' },
    ],
  });
  await settle();

  return ref;
}

function clickButton(text: string): void {
  const [pane] = openPanes();
  const buttons = [...pane.querySelectorAll('button')];

  buttons.find((button) => button.textContent?.trim() === text)!.click();
}

function choices(): NodeListOf<HTMLInputElement> {
  const [pane] = openPanes();
  return pane.querySelectorAll<HTMLInputElement>('input[name="kept-result"]');
}

afterEach(cleanUpPage);

it.each(['Cancel', 'Escape'])('asks before discarding the choice via %s', async (method) => {
  const ref = await open();
  choices()[1].click();
  await settle();

  const leave = () => (method === 'Cancel' ? clickButton('Cancel') : press('Escape'));
  leave();
  await settle();

  const [pane] = openPanes();
  expect(pane.textContent).toContain('Leave without saving?');
  expect(pane.textContent).toContain('The two prints aren’t merged yet.');

  clickButton('Keep editing');
  await settle();
  expect(choices()[1].checked).toBe(true);

  leave();
  await settle();
  clickButton('Discard changes');
  await settle();
  await expect(ref.closed).resolves.toBeUndefined();
});

it('closes straight away when the original choice is restored', async () => {
  const ref = await open();
  choices()[1].click();
  choices()[0].click();
  await settle();

  press('Escape');
  await settle();

  expect(openPanes()).toHaveLength(0);
  await expect(ref.closed).resolves.toBeUndefined();
});
