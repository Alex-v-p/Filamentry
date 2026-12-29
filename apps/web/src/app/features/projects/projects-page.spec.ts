import { HttpTestingController } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';

import { cleanUpPage, settle } from '../../shared/ui/surface/surface-testing';
import {
  CHANGED_ELSEWHERE,
  answer,
  button,
  dialogText,
  loseAnswer,
  press,
  setUpOrganise,
  toastText,
} from '../library/select/organise-testing';
import type { PlanItem } from '../planner/data/read-projects';
import { ProjectsPage } from './projects-page';
import { project } from './projects-testing';

const LIST = '/api/v1/planner/items';

const GUARD = `${LIST}/project-Fan%20guard`;

const NOTHING_USED = {
  version: 3,
  prints_freed: 0,
  freed_g: '0',
  kept_g: '0',
  kept: [],
  has_prints: false,
};

const STOPPED = { version: 4, freed_g: '0', kept_g: '0', can_undo: true };

describe('ProjectsPage', () => {
  let http: HttpTestingController;
  let fixture: ComponentFixture<ProjectsPage>;

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise();
    fixture = TestBed.createComponent(ProjectsPage);
    document.querySelector('main')!.append(fixture.nativeElement);
    await settle();
  });

  afterEach(cleanUpPage);

  const text = () => (fixture.nativeElement as HTMLElement).textContent ?? '';

  /** Answers both requests of the page: the rows, and the number on the other chip. */
  async function answerLists(open: PlanItem[], finished: PlanItem[]): Promise<void> {
    const requests = http.match((request) => request.url === LIST);

    expect(requests.length).toBe(2);

    for (const { request, flush } of requests.map((one) => ({
      request: one.request,
      flush: (body: object) => one.flush(body),
    }))) {
      const items = request.params.get('show') === 'finished' ? finished : open;

      flush({ items, total: items.length, limit: 24, offset: 0 });
    }

    await settle();
  }

  async function openMenuOf(name: string): Promise<void> {
    (fixture.nativeElement as HTMLElement)
      .querySelector<HTMLElement>(`[aria-label="Options for ${name}"]`)!
      .click();
    await settle();
  }

  async function askToStop(): Promise<void> {
    await answerLists([project('Fan guard')], []);
    await openMenuOf('Fan guard');
    pressItem('Stop this project');
    await answer(http, `${GUARD}/stop`, NOTHING_USED);
  }

  /** A menu item can have a second line. */
  function pressItem(start: string): void {
    [...document.querySelectorAll<HTMLElement>('[role=menuitem]')]
      .find((item) => item.textContent?.trim().startsWith(start))!
      .click();
  }

  it('moves an open project to Next in one tap using its queue version', async () => {
    const guard = project('Fan guard');
    await answerLists([guard], []);
    const url = '/api/v1/planner/queue';
    const item = {
      item_id: 'wish',
      project_id: guard.project_id,
      run_ids: ['run'],
      state: 'queued',
      reasons: [],
      version: 7,
    };
    await answer(http, url, [item]);
    await press('Next');
    const move = http.expectOne(url + '/wish');
    expect(move.request.body).toEqual({ operation: 'next', version: 7 });
    http.expectNone((req) => req.url.endsWith('/stop'));
  });

  it('links to the current plan', () => {
    expect(button('Open plan').getAttribute('href')).toBe('/planner');
  });

  it('stops a project after the question, and Undo opens it again', async () => {
    await askToStop();

    expect(dialogText()).toContain('Stop Fan guard?');
    expect(dialogText()).toContain('Nothing is printed yet. The model stays in your library');

    await press('Stop project');

    const stop = http.expectOne(`${GUARD}/stop`);

    expect(stop.request.method).toBe('POST');
    expect(stop.request.body).toEqual({ version: 3 });
    stop.flush(STOPPED);
    await settle();
    await answerLists([], [project('Fan guard', { state: 'stopped' })]);

    expect(toastText()).toContain('Fan guard stopped');
    expect(text()).toContain('Nothing left to print');

    await press('Undo');

    const open = http.expectOne(`${GUARD}/open`);

    expect(open.request.body).toEqual({ version: 4 });
    open.flush({ version: 5 });
    await settle();
    await answerLists([project('Fan guard', { version: 5 })], []);

    expect(text()).toContain('Fan guard');
  });

  it('has no Undo when filament came free', async () => {
    await askToStop();
    await press('Stop project');
    await answer(http, `${GUARD}/stop`, { ...STOPPED, freed_g: '17', can_undo: false });

    expect(toastText()).toContain('Fan guard stopped, 17 g is free again');
    expect(() => button('Undo')).toThrow();
  });

  it('says that nothing was stopped, and asks again with what is true now', async () => {
    await askToStop();
    await press('Stop project');
    await answer(http, `${GUARD}/stop`, CHANGED_ELSEWHERE, 409);

    expect(dialogText()).toContain('Nothing was stopped');

    await answer(http, `${GUARD}/stop`, { ...NOTHING_USED, version: 8 });
    await press('Stop project');

    expect(http.expectOne(`${GUARD}/stop`).request.body).toEqual({ version: 8 });
  });

  it('doesn’t say whether it stopped while there is no answer', async () => {
    await askToStop();
    await press('Stop project');
    await loseAnswer(http, `${GUARD}/stop`);

    expect(dialogText()).toContain('No answer. It may have worked.');
    expect(button('Check again')).toBeTruthy();
  });

  it('opens a stopped project again from Finished', async () => {
    await answerLists([], [project('Fan guard')]);
    await press('Show finished');
    await answerLists(
      [],
      [project('Fan guard', { state: 'stopped', closed_at: '2026-01-15T17:00:00Z' })],
    );

    expect(text()).toContain('Stopped');
    expect(text()).toContain('15 Jan 2026');

    await openMenuOf('Fan guard');
    pressItem('Open again');
    await settle();
    await answer(http, `${GUARD}/open`, { version: 4 });

    expect(toastText()).toContain('Fan guard is open again');
  });

  it('doesn’t offer to open the old version again', async () => {
    const stopped = project('Fan guard', { state: 'stopped' });

    await answerLists([], [stopped]);
    await press('Show finished');
    await answerLists([], [stopped]);
    await openMenuOf('Fan guard');
    pressItem('Open again');
    await settle();
    await answer(http, `${GUARD}/open`, CHANGED_ELSEWHERE, 409);

    expect(toastText()).toContain('Fan guard isn’t opened again.');
    expect(() => button('Try again')).toThrow();
    // The lists are read again.
    await answerLists([], [{ ...stopped, version: 8 }]);
  });

  it('says what goes on in an open project, and "Not planned" only when nothing does', async () => {
    const nothing = project('Idle').progress;
    const holding = { ...nothing, holds_filament: true };

    await answerLists(
      [
        project('Idle'),
        project('Busy', { progress: { ...holding, is_printing: true } }),
        project('Done', { progress: { ...holding, has_print_to_confirm: true } }),
        project('Held', { progress: holding }),
      ],
      [],
    );

    const rows = [...(fixture.nativeElement as HTMLElement).querySelectorAll('li')].map(
      (row) => row.textContent ?? '',
    );

    expect(rows.map((row) => row.includes('Not planned'))).toEqual([true, false, false, false]);
    expect(rows[1]).toContain('Printing now');
    expect(rows[2]).toContain('Print to confirm');
  });

  it('says why a project of a deleted model can’t be opened again', async () => {
    await answerLists([], [project('Gone')]);
    await press('Show finished');
    await answerLists([], [project('Gone', { state: 'stopped', model_name: null })]);
    await openMenuOf('Unknown model');

    expect(document.body.textContent).toContain('Its model was deleted');
  });
});
