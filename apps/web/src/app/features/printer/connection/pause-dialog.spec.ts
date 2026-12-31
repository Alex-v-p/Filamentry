import { TestBed } from '@angular/core/testing';

import { Surfaces } from '../../../shared/ui/surface';
import {
  cleanUpPage,
  find,
  setUpSurfaces,
  settle,
} from '../../../shared/ui/surface/surface-testing';
import { PauseData, PauseDialog } from './pause-dialog';

async function ask(data: PauseData) {
  const { opener } = await setUpSurfaces();
  const surface = TestBed.inject(Surfaces).open<PauseDialog, PauseData, true>(PauseDialog, {
    kind: 'dialog',
    title: 'Pause monitoring?',
    origin: opener,
    data,
  });

  await settle();

  return surface;
}

function press(name: string): void {
  [...find('app-pause-dialog').querySelectorAll('button')]
    .find((one) => one.textContent.includes(name))!
    .click();
}

describe('asking before the monitoring pauses', () => {
  afterEach(() => cleanUpPage());

  it('names the end, and pauses only on "Pause monitoring"', async () => {
    const surface = await ask({ length: 'hour', until: '19:26' });

    expect(find('app-pause-dialog').textContent).toContain('until 19:26');
    press('Pause monitoring');
    expect(await surface.closed).toBe(true);
  });

  it('changes nothing on "Keep watching"', async () => {
    const surface = await ask({ length: 'until_on', until: '19:26' });

    expect(find('app-pause-dialog').textContent).toContain('until you turn it on');
    press('Keep watching');
    expect(await surface.closed).not.toBe(true);
  });
});
