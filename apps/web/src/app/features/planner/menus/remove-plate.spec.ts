import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import {
  CHANGED_ELSEWHERE,
  answer,
  button,
  loseAnswer,
  press,
  setUpOrganise,
  toastText,
} from '../../library/select/organise-testing';
import { project } from '../../projects/projects-testing';
import { ProjectChanges } from '../data/project-changes';
import type { PlanItem } from '../data/read-projects';
import { RemovePlate } from './remove-plate';

const plate = (name: string, isWaiting = true): PlanItem['plates'][number] => ({
  plate_id: name,
  name,
  number: null,
  prints: [
    { run_id: `run-${name}`, copy_number: 1, is_demo: false, is_waiting: isWaiting, spools: [] },
  ],
});

const REMOVE = '/api/v1/planner/items/project-box/plates/holder/remove';

describe('RemovePlate', () => {
  let http: HttpTestingController;
  let plates: RemovePlate;

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise();
    plates = TestBed.inject(RemovePlate);
  });

  afterEach(cleanUpPage);

  it('removes a plate, with Undo', async () => {
    const item = project('box', { plates: [plate('holder'), plate('frame')] });

    plates.menuItem(item, 'holder')!.run!();
    await answer(http, REMOVE, {
      version: 4,
      event_id: 'event-1',
    });

    expect(toastText()).toContain('holder removed');

    await press('Undo');
    http.expectOne('/api/v1/planner/undo/event-1');
    await settle();
  });

  it('offers Undo too when only the look-up knows that it worked', async () => {
    const item = project('box', { plates: [plate('holder'), plate('frame')] });

    plates.menuItem(item, 'holder')!.run!();
    await loseAnswer(http, REMOVE);
    await press('Check again');
    http
      .expectOne((request) => request.url.endsWith('/outcome'))
      .flush({ state: 'done', result: { version: 4, event_id: 'event-1' } });
    await settle();

    expect(toastText()).toContain('holder removed');

    await press('Undo');
    http.expectOne('/api/v1/planner/undo/event-1');
  });

  it('doesn’t offer to send the old version again', async () => {
    const item = project('box', { plates: [plate('holder'), plate('frame')] });
    const before = TestBed.inject(ProjectChanges).latest();

    plates.menuItem(item, 'holder')!.run!();
    await answer(http, REMOVE, CHANGED_ELSEWHERE, 409);

    expect(toastText()).toContain('holder isn’t removed. It was changed on another device.');
    expect(() => button('Try again')).toThrow();
    expect(TestBed.inject(ProjectChanges).latest()).toBe(before + 1);
  });

  it('is grey for the only plate, and not there for one that started', () => {
    const only = project('box', { plates: [plate('holder')] });
    const started = project('box', { plates: [plate('holder', false), plate('frame')] });

    expect(plates.menuItem(only, 'holder')!.unavailable).toBe(
      'This is the only plate. Stop the project instead.',
    );
    expect(plates.menuItem(started, 'holder')).toBeNull();
  });
});
