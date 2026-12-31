import { HttpTestingController } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';

import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { loseAnswer, press, setUpOrganise } from '../../library/select/organise-testing';
import { ModelStore } from '../data/model-store';
import { ModelBuilds } from './model-builds';

const PROJECTS = '/api/v1/planner/projects';
const PAGE = '/api/v1/catalogue/models/nas/page';
const DETAIL = '/api/v1/library/models/nas';
const FAILED = '/api/v1/planner/pieces/failed';
const EDIT = '/api/v1/planner/edit';
const DRAFT = '/api/v1/planner/draft';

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
    good_prints: [{ attempt_id: 'print', revision_id: 'rail-1', pieces: 1 }],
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

const plate = (id: string, ...names: string[]) => ({
  plate_id: id,
  number: id,
  name: null,
  part_names: names,
});

const twoParts = {
  ...project,
  progress: {
    ...project.progress,
    parts: [
      project.progress.parts[0],
      { ...project.progress.parts[0], part_id: 'grille', name: 'Grille' },
    ],
  },
};

const edit = {
  projects: [
    {
      project_id: 'build',
      plates: [plate('01', 'Drive rail'), plate('03', 'Drive rail'), plate('05', 'Grille')],
    },
  ],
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

  afterEach(() => {
    vi.restoreAllMocks();
    cleanUpPage();
  });

  const text = () => (fixture.nativeElement as HTMLElement).textContent ?? '';

  async function reply(path: string, body: unknown, show?: string): Promise<void> {
    await settle();

    const requests = http.match(
      (request) => request.url === path && (!show || request.params.get('show') === show),
    );

    requests.forEach((request) => request.flush(body as object));
    await settle();
  }

  async function open(builds: unknown[], history: unknown = detail): Promise<void> {
    await reply(PAGE, { model: { id: 'nas', is_archived: false }, parts: { parts: [] } });
    await reply(DETAIL, history);
    await reply(PROJECTS, { items: builds }, 'open');
    await reply(PROJECTS, { items: [] }, 'finished');
  }

  async function partAction(name: string, label: string): Promise<void> {
    fixture.nativeElement.querySelector(`button[aria-label="More for ${name}"]`).click();
    await settle();
    await press(label);
  }

  it('opens "What to build" when the address asks for a plan', async () => {
    await TestBed.inject(Router).navigateByUrl('/?plan=1');
    await open([]);
    // The Builds loading state may still be showing after both lists have answered.
    await vi.waitFor(() => {
      TestBed.tick();
      expect(fixture.nativeElement.querySelector('app-parts-choice')).not.toBeNull();
    });
    await settle();
    http.expectOne(DETAIL).flush({ name: 'NAS enclosure', parts: [] });

    await vi.waitFor(() => {
      TestBed.tick();
      expect(text()).toContain('What to build: NAS enclosure');
      expect(document.activeElement?.textContent).toContain('What to build: NAS enclosure');
    });
    expect(TestBed.inject(Router).url).not.toContain('plan=1');
  });

  it('asks for another build, not a bigger one, while a build is open', async () => {
    await TestBed.inject(Router).navigateByUrl('/?plan=1');
    await open([project]);

    expect(text()).not.toContain('What to build');
    expect(fixture.nativeElement.querySelector('app-another-build')).not.toBeNull();
    expect(document.activeElement?.textContent).toContain('Build another one');
    expect(TestBed.inject(Router).url).not.toContain('plan=1');
  });

  it('shows how far the build of this model is and what is left', async () => {
    await open([project, { ...project, project_id: 'other', model_id: 'box' }]);

    expect(text()).toContain('1 of 2 pieces');
    expect(text()).toContain('1 piece still needed · Not planned yet');
    expect(fixture.nativeElement.querySelector('select')).toBeNull();
  });

  it('shows a failure reported later for an adopted piece even after it leaves the good list', async () => {
    const parts = [{ ...project.progress.parts[0], failed_later: true }];
    await open([{ ...project, progress: { ...project.progress, parts, good_prints: [] } }]);
    expect(text()).toContain('Failed later, 1 piece still needed');
  });

  it('shows the dated failure of both parts while their retry is planned', async () => {
    vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2026-12-29T10:00:00Z'));
    const parts = twoParts.progress.parts.map((part) => ({ ...part, ready: 0, planned: 1 }));
    await open([{ ...twoParts, progress: { ...twoParts.progress, parts } }], {
      parts: parts.map((part) => ({
        id: part.part_id,
        revisions: [
          {
            prints: [
              {
                outcome: 'failed',
                project_id: 'build',
                copies_good: 0,
                copies_failed: 1,
                finished_at: '2026-12-28T19:00:00Z',
              },
            ],
          },
        ],
      })),
    });

    expect(text().match(/Failed on 28 Dec, 1 piece still needed/g)).toHaveLength(2);
    expect(text().match(/1 planned/g)).toHaveLength(2);
  });

  it('shows the dated failure of both parts while their retry is planned when nobody counted the pieces', async () => {
    vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2026-12-29T10:00:00Z'));
    const parts = twoParts.progress.parts.map((part) => ({ ...part, ready: 0, planned: 1 }));
    await open([{ ...twoParts, progress: { ...twoParts.progress, parts } }], {
      parts: parts.map((part) => ({
        id: part.part_id,
        revisions: [
          {
            prints: [
              {
                outcome: 'failed',
                project_id: 'build',
                copies_good: null,
                copies_failed: null,
                finished_at: '2026-12-28T19:00:00Z',
              },
            ],
          },
        ],
      })),
    });

    expect(text().match(/Failed on 28 Dec, 1 piece still needed/g)).toHaveLength(2);
    expect(text().match(/1 planned/g)).toHaveLength(2);
  });

  it('only shows a failed print on the build it was made for', async () => {
    vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2026-12-29T10:00:00Z'));
    const [part] = detail.parts;
    await open([project, { ...project, project_id: 'other' }], {
      parts: [
        {
          ...part,
          revisions: [
            {
              prints: [
                {
                  project_id: 'other',
                  outcome: 'failed',
                  copies_failed: 1,
                  finished_at: '2026-12-28T19:00:00Z',
                },
              ],
            },
          ],
        },
      ],
    });

    expect(text()).not.toContain('Failed on 28 Dec');

    const menu: HTMLSelectElement = fixture.nativeElement.querySelector('select');
    menu.value = 'other';
    menu.dispatchEvent(new Event('change'));
    await settle();

    expect(text()).toContain('Failed on 28 Dec');
  });

  it('puts the part actions behind menus with one link to the plan', async () => {
    await open([twoParts]);

    const page = fixture.nativeElement as HTMLElement;

    expect(
      [...page.querySelectorAll('a')].filter((link) => link.textContent?.trim() === 'Open plan'),
    ).toHaveLength(1);
    expect(page.querySelectorAll('button[aria-haspopup="menu"]')).toHaveLength(2);
    expect(text()).not.toContain('Print more of this part');

    await partAction('Drive rail', 'Print more of this part');
    await press('Cancel');

    expect(document.activeElement?.getAttribute('aria-label')).toBe('More for Drive rail');
  });

  it('offers to plan a print when there is no build', async () => {
    await open([]);

    expect(text()).toContain('Plan a print');
  });

  it('marks a good piece as failed, with the print it came from', async () => {
    await open([project]);
    await partAction('Drive rail', 'This one doesn’t work');
    await press('Mark as failed');

    const sent = http.expectOne((request) => request.url === FAILED);

    expect(sent.request.body).toEqual({
      attempt_id: 'print',
      revision_id: 'rail-1',
      count: 1,
      project_id: 'build',
    });
  });

  it('offers only the prints of the chosen build, and says so when there are none', async () => {
    const [part] = detail.parts;
    const [print] = part.revisions[0].prints;
    const newer = { ...print, attempt_id: 'newer', finished_at: '2026-01-12T10:00:00Z' };
    const other = {
      ...project,
      project_id: 'other',
      progress: {
        ...project.progress,
        good_prints: [{ attempt_id: 'newer', revision_id: 'rail-1', pieces: 1 }],
      },
    };
    const empty = {
      ...project,
      project_id: 'empty',
      progress: { ...project.progress, good_prints: [] },
    };

    await reply(PAGE, { model: { id: 'nas', is_archived: false }, parts: { parts: [] } });
    await reply(DETAIL, { parts: [{ ...part, revisions: [{ prints: [newer, print] }] }] });
    await reply(PROJECTS, { items: [project, other, empty] }, 'open');
    await reply(PROJECTS, { items: [] }, 'finished');
    await partAction('Drive rail', 'This one doesn’t work');

    expect(checkedRadios().length).toBe(0);

    await press('Mark as failed');

    expect(http.expectOne((request) => request.url === FAILED).request.body.attempt_id).toBe(
      'print',
    );

    const menu = fixture.nativeElement.querySelector('select') as HTMLSelectElement;

    menu.value = 'other';
    menu.dispatchEvent(new Event('change'));
    await settle();
    await partAction('Drive rail', 'This one doesn’t work');
    await press('Mark as failed');

    // Another build is another request, also while the first one has no answer yet.
    expect(http.expectOne((request) => request.url === FAILED).request.body).toMatchObject({
      attempt_id: 'newer',
      project_id: 'other',
    });

    menu.value = 'empty';
    menu.dispatchEvent(new Event('change'));
    await settle();
    await partAction('Drive rail', 'This one doesn’t work');

    expect(text()).toContain('This build has no good piece of Drive rail.');
    expect(fixture.nativeElement.querySelector('app-failed-piece')).toBeNull();
  });

  const checkedRadios = () => document.querySelectorAll('input[type="radio"]:checked');

  it('starts a new panel for another part, with its own plate', async () => {
    await open([twoParts]);
    await partAction('Drive rail', 'Print more of this part');
    await reply(EDIT, edit);
    document.querySelectorAll<HTMLInputElement>('input[type="radio"]')[1]!.click();
    await settle();

    await partAction('Grille', 'Print more of this part');
    await reply(EDIT, edit);

    expect(text()).toContain('Print more: Grille');
    expect(checkedRadios().length).toBe(1);

    await press('Add to the next plan');
    await reply(DRAFT, { changes: [] });

    const sent = http.expectOne((request) => request.url === DRAFT);

    expect(sent.request.body.changes[0].plate_id).toBe('05');
  });

  it('explains a full plate draft at the count and action without dropping a copy', async () => {
    await open([project]);
    await partAction('Drive rail', 'Print more of this part');
    await reply(EDIT, edit);
    await press('Add to the next plan');
    await reply(DRAFT, {
      changes: [
        {
          is_used: true,
          change: { kind: 'print_again', project_id: 'build', plate_id: '01', times: 99 },
        },
      ],
    });
    const panel = document.querySelector('app-print-more')!;
    expect(panel.querySelector('.err-t')?.textContent).toContain('99 copies');
    expect(panel.querySelector('app-submit-summary button')?.textContent).toContain('99 copies');
    http.expectNone((req) => req.url === DRAFT && req.method === 'PATCH');
  });

  it('opens the same panel again with its form, and closes it after adding', async () => {
    await open([project]);
    await partAction('Drive rail', 'Print more of this part');
    await reply(EDIT, edit);
    await press('Add to the next plan');
    await reply(DRAFT, { changes: [] });
    await reply(DRAFT, { changes: [] });

    expect(text()).toContain('Added. Nothing changes until you accept the new plan.');

    await partAction('Drive rail', 'Print more of this part');
    await reply(EDIT, edit);

    expect(text()).not.toContain('Added. Nothing changes');
    expect(text()).toContain('How many times');

    await press('Add to the next plan');
    await reply(DRAFT, { changes: [] });
    await reply(DRAFT, { changes: [] });
    await press('Close');

    expect(text()).not.toContain('Print more: Drive rail');
  });

  it('asks once whether pieces of an older revision still count', async () => {
    const revision_questions = [
      {
        revision_id: 'rail-1',
        part_id: 'rail',
        part_name: 'Drive rail',
        revision_label: '1',
        in_use_label: '2',
        pieces: 1,
      },
    ];

    await open([{ ...project, progress: { ...project.progress, revision_questions } }]);

    expect(text()).toContain('Drive rail is revision 2 now');
    expect(text()).toContain('1 good piece of revision 1 doesn’t count in this build now.');

    await press('Keep the one I have');

    const sent = http.expectOne((request) => request.url === `${PROJECTS}/build/revisions/rail-1`);

    expect(sent.request.body).toEqual({ counts: true, may_be_printed: false });
    sent.flush({ progress: project.progress, event_id: 'event' });
    await settle();
    await open([{ ...project, progress: { ...project.progress, revision_questions: [] } }]);

    expect(text()).not.toContain('Drive rail is revision 2 now');
  });

  it('never calls a lost answer a no, and doesn’t send it twice', async () => {
    await open([project]);
    await partAction('Drive rail', 'This one doesn’t work');
    await press('Mark as failed');
    await loseAnswer(http, FAILED);

    expect(text()).toContain('No answer. It may have worked.');
    expect(text()).not.toContain('Nothing was changed');

    await press('Cancel');
    await partAction('Drive rail', 'This one doesn’t work');

    expect(text()).toContain('No answer. It may have worked.');

    await press('Mark as failed');

    expect(http.match((request) => request.url === FAILED).length).toBe(0);
  });

  it('moves the focus to the panel that opened', async () => {
    await open([project]);
    const scroll = vi.fn();
    const original = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'scrollIntoView');
    Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', {
      configurable: true,
      value: scroll,
    });

    try {
      await partAction('Drive rail', 'Print more of this part');

      expect(document.activeElement?.tagName).toBe('H3');
      expect(document.activeElement?.textContent).toContain('Print more: Drive rail');
      expect(scroll).toHaveBeenCalledWith({ block: 'center' });
      expect(scroll.mock.contexts).toContain(document.activeElement);
    } finally {
      if (original) {
        Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', original);
      } else {
        Reflect.deleteProperty(HTMLElement.prototype, 'scrollIntoView');
      }
    }
  });

  it('reads the builds again with each refresh, also when the model is unchanged', async () => {
    await open([project]);
    TestBed.inject(ModelStore).reload();
    await open([project, { ...project, project_id: 'second' }]);

    expect(fixture.nativeElement.querySelector('select')).not.toBeNull();
  });
});
