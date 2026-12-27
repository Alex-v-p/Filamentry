import { HttpTestingController } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';

import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { answer, button, setUpOrganise } from '../../library/select/organise-testing';
import { EditPage } from './edit-page';

const EDIT = '/api/v1/planner/edit';
const DRAFT = '/api/v1/planner/draft';

const TOTALS = { plates: 0, grams: null, duration_s: null, without: [] };

const VIEW = {
  draft_version: 1,
  has_changes: false,
  can_calculate: false,
  projects: [
    {
      project_id: 'p1',
      model_id: 'guard',
      name: 'Fan guard',
      has_several_parts: false,
      sets: 1,
      is_demo: false,
      deadline_at: null,
      when_late: null,
      colours: [],
      needed: TOTALS,
      with_optional: null,
      plates: [
        {
          plate_id: 'a',
          number: '01',
          name: 'Guard',
          part_names: [],
          run_ids: ['r1'],
          status: null,
          can_be_changed: true,
          can_be_removed: false,
          copies: 1,
          fewest_copies: 0,
          is_optional: false,
          overnight: 'as_rules',
          never_overnight_is_possible: true,
          after_plate_ids: [],
          can_go_after: [],
          waits_for_fit_of: [],
          has_fit_check: false,
          is_left_out: false,
          pinned_places: [],
          lines: [],
          duration_s: null,
          waste_missing: false,
        },
      ],
    },
  ],
};

describe('EditPage', () => {
  let http: HttpTestingController;
  let fixture: ComponentFixture<EditPage>;

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise();
    fixture = TestBed.createComponent(EditPage);
    document.querySelector('main')!.append(fixture.nativeElement);
    await answer(http, EDIT, VIEW);
  });

  afterEach(cleanUpPage);

  it('says what is missing, and has nothing to discard or calculate yet', () => {
    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';

    expect(text).toContain('No estimate');
    expect(text).toContain('Nothing changed yet');
    expect(button('Discard changes').getAttribute('aria-disabled')).toBe('true');
    expect(button('See the new plan').getAttribute('aria-disabled')).toBe('true');
  });

  it('stores a choice in the draft at once', async () => {
    [...document.querySelectorAll<HTMLInputElement>('input[type=radio]')][1].click();
    await settle();

    const change = http.expectOne(DRAFT);

    expect(change.request.method).toBe('PATCH');
    expect(change.request.body).toEqual({
      changes: [{ kind: 'needed', project_id: 'p1', plate_id: 'a', is_optional: true }],
    });
  });
});
