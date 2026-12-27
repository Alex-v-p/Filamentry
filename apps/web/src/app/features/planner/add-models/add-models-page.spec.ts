import { HttpTestingController } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';

import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { answer, press, setUpOrganise } from '../../library/select/organise-testing';
import { AddModelsPage } from './add-models-page';

const LIST = '/api/v1/planner/add/models';
const ADD = '/api/v1/planner/projects';
const PRINTED = '/api/v1/planner/models/nas/printed-before';

function model(id: string, name: string, severalParts = false) {
  return {
    model_id: id,
    name,
    is_demo: false,
    is_in_plan: false,
    has_several_parts: severalParts,
    plates: 1,
    can_be_added: true,
    why_not: null,
    grams: null,
    duration_s: null,
    estimate_state: null,
    fits: 'cannot_judge',
    spool: null,
    added_at: '2026-01-15T17:00:00Z',
  };
}

const part = (id: string, name: string) => ({
  id,
  name,
  kind: 'required',
  quantity: 1,
  best_revision_id: `${id}-1`,
  is_proven: false,
  version: 1,
  revisions: [{ id: `${id}-1` }],
});

describe('AddModelsPage', () => {
  let http: HttpTestingController;
  let fixture: ComponentFixture<AddModelsPage>;

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise();
    vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);
    fixture = TestBed.createComponent(AddModelsPage);
    document.querySelector('main')!.append(fixture.nativeElement);
    await settle();
  });

  afterEach(cleanUpPage);

  const text = () => (fixture.nativeElement as HTMLElement).textContent ?? '';

  async function showList(items: ReturnType<typeof model>[]): Promise<void> {
    await answer(http, LIST, {
      items,
      total: items.length,
      limit: 24,
      offset: 0,
      all: items.length,
      has_estimate: 0,
      fits_filament: 0,
    });
  }

  async function tick(): Promise<void> {
    (fixture.nativeElement as HTMLElement)
      .querySelector<HTMLInputElement>('input[type=checkbox]')!
      .click();
    await settle();
  }

  it('stores nothing until the button, then adds all ticked models at once', async () => {
    await showList([model('guard', 'Fan guard')]);
    await tick();

    http.expectNone(ADD);

    await press('Add 1 model');

    const add = http.expectOne(ADD);

    expect(add.request.body.models).toEqual([
      { model_id: 'guard', sets: 1, parts: [], printed_before: [], is_another_one: false },
    ]);
    add.flush({ project_ids: ['p1'], has_accepted_plan: true });
    await settle();
  });

  it('adds nothing while the question about printed pieces is open', async () => {
    await showList([model('nas', 'NAS enclosure', true)]);
    await tick();
    await press('Next: choose parts');
    await answer(http, '/api/v1/library/models/nas', {
      name: 'NAS enclosure',
      parts: [part('frame', 'Frame'), part('rail', 'Drive rail')],
    });
    await settle();

    const printed = http.expectOne((request) => request.url === PRINTED);

    printed.flush({
      questions: [
        {
          model_id: 'nas',
          model_name: 'NAS enclosure',
          revision_id: 'frame-1',
          part_name: 'Frame',
          revision_label: '1',
          is_in_use: true,
          pieces: 1,
        },
      ],
    });
    await settle();
    await press('Add 1 model');

    http.expectNone(ADD);
    expect(text()).toContain('Choose an answer.');
    expect(text()).toContain('First answer the question about pieces you already printed.');

    [...document.querySelectorAll<HTMLInputElement>('input[type=radio]')][0].click();
    await settle();

    expect(text()).toContain('1 already printed, none to print');

    await press('Add 1 model');

    expect(http.expectOne(ADD).request.body.models[0].printed_before).toEqual([
      { revision_id: 'frame-1', use_them: true, offered: 1 },
    ]);
  });

  it('sends a new key when the same choice goes out again after a refusal', async () => {
    await showList([model('guard', 'Fan guard')]);
    await tick();
    await press('Add 1 model');

    const first = http.expectOne(ADD);

    first.flush(
      { code: 'request_closed', detail: 'Closed.', status: 409, about_key: true },
      { status: 409, statusText: 'Refused' },
    );
    await settle();
    await press('Add 1 model');

    const second = http.expectOne(ADD);

    expect(second.request.headers.get('Idempotency-Key')).not.toBe(
      first.request.headers.get('Idempotency-Key'),
    );
  });

  it('asks which parts to print when one of two parts has no file', async () => {
    await showList([model('nas', 'NAS bracket', true)]);
    await tick();
    await press('Next: choose parts');
    await answer(http, '/api/v1/library/models/nas', {
      name: 'NAS bracket',
      parts: [part('frame', 'Frame'), { ...part('lid', 'Lid'), best_revision_id: null }],
    });
    await settle();
    http.expectOne((request) => request.url === PRINTED).flush({ questions: [] });
    await settle();

    expect(text()).toContain('Lid: no file yet');

    await press('Add 1 model');

    expect(http.expectOne(ADD).request.body.models[0].parts).toEqual([
      { part_id: 'frame', is_included: true },
    ]);
  });
});
