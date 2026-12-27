import { HttpTestingController } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';

import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { press, setUpOrganise } from '../../library/select/organise-testing';
import { ModelStore } from '../data/model-store';
import { ModelBuilds } from './model-builds';

const PROJECTS = '/api/v1/planner/projects';
const PAGE = '/api/v1/catalogue/models/nas/page';
const DETAIL = '/api/v1/library/models/nas';
const FAILED = '/api/v1/planner/pieces/failed';

const project = {
  project_id: 'build',
  model_id: 'nas',
  status: 'not_planned',
  reason: null,
  sets: 1,
  closed_at: null,
  progress: {
    pieces_ready: 1,
    pieces_needed: 2,
    plates_unknown: 0,
    plates_done: 1,
    plates_total: 2,
    parts: [
      {
        part_id: 'rail',
        name: 'Drive rail',
        kind: 'needed',
        needed: 2,
        ready: 1,
        printing: 0,
        to_confirm: 0,
        planned: 0,
        still_to_do: 1,
        spare: 0,
      },
    ],
  },
};

const detail = {
  parts: [
    {
      id: 'rail',
      revisions: [
        {
          prints: [
            {
              attempt_id: 'print',
              revision_id: 'rail-1',
              copies_good: 1,
              finished_at: '2026-01-10T10:00:00Z',
            },
          ],
        },
      ],
    },
  ],
};

describe('ModelBuilds', () => {
  let http: HttpTestingController;
  let fixture: ComponentFixture<ModelBuilds>;

  beforeEach(async () => {
    http = await setUpOrganise([ModelStore]);
    TestBed.inject(ModelStore).modelId.set('nas');
    fixture = TestBed.createComponent(ModelBuilds);
    document.querySelector('main')!.append(fixture.nativeElement);
    await settle();
  });

  afterEach(cleanUpPage);

  const text = () => (fixture.nativeElement as HTMLElement).textContent ?? '';

  async function reply(path: string, body: unknown, show?: string): Promise<void> {
    await settle();

    const requests = http.match(
      (request) => request.url === path && (!show || request.params.get('show') === show),
    );

    requests.forEach((request) => request.flush(body as object));
    await settle();
  }

  async function open(builds: unknown[]): Promise<void> {
    await reply(PAGE, { model: { id: 'nas', is_archived: false }, parts: { parts: [] } });
    await reply(DETAIL, detail);
    await reply(PROJECTS, { items: builds }, 'open');
    await reply(PROJECTS, { items: [] }, 'finished');
  }

  it('shows how far the build of this model is and what is left', async () => {
    await open([project, { ...project, project_id: 'other', model_id: 'box' }]);

    expect(text()).toContain('1 of 2 pieces');
    expect(text()).toContain('1 of 2 ready, 1 still to do');
    expect(fixture.nativeElement.querySelector('select')).toBeNull();
  });

  it('offers to plan a print when there is no build', async () => {
    await open([]);

    expect(text()).toContain('Plan a print');
  });

  it('marks a good piece as failed, with the print it came from', async () => {
    await open([project]);
    await press('This one doesn’t work');
    await press('Mark as failed');

    const sent = http.expectOne((request) => request.url === FAILED);

    expect(sent.request.body).toEqual({ attempt_id: 'print', revision_id: 'rail-1', count: 1 });
  });
});
