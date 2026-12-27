import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { answer, press, setUpOrganise, toastText } from '../../library/select/organise-testing';
import { project } from '../../projects/projects-testing';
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
    await answer(http, '/api/v1/planner/items/project-box/plates/holder/remove', {
      version: 4,
      event_id: 'event-1',
    });

    expect(toastText()).toContain('holder removed');

    await press('Undo');
    http.expectOne('/api/v1/planner/undo/event-1');
    await settle();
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
