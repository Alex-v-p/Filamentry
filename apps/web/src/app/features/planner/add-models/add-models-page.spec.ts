import { waitingWords } from './queue-actions';
import { HttpTestingController } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';

import { makeQuickFixtures } from '../../../core/api/quick-fixtures';
import { problemBody } from '../../../core/saves/save-testing';
import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { answer, press, setUpOrganise } from '../../library/select/organise-testing';
import { WaitingProjects } from '../states/waiting-projects';
import { AddModelsPage } from './add-models-page';

const QUEUE = '/api/v1/planner/queue';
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
  });

  afterEach(cleanUpPage);

  const text = () => (fixture.nativeElement as HTMLElement).textContent ?? '';

  async function showList(items: ReturnType<typeof model>[]): Promise<void> {
    fixture = TestBed.createComponent(AddModelsPage);
    document.querySelector('main')!.append(fixture.nativeElement);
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

  it('scene 6 opens Choose models and queues twelve plates in two taps', async () => {
    const start = TestBed.createComponent(WaitingProjects);
    start.componentRef.setInput('items', []);
    start.componentRef.setInput('total', 0);
    start.detectChanges();
    const choose = [...(start.nativeElement as HTMLElement).querySelectorAll('a')].find(
      (link) => link.textContent?.trim() === 'Choose models',
    )!;
    const taps: string[] = [];
    choose.addEventListener('click', () => taps.push('Choose models'));
    expect(choose.getAttribute('href')).toBe('/planner/add');
    choose.click();
    expect(TestBed.inject(Router).navigateByUrl).toHaveBeenCalledOnce();
    start.destroy();

    await showList([{ ...model('nas', 'Enclosure', true), plates: 12 }]);
    fixture.nativeElement.addEventListener('click', () => taps.push('Add'));
    await press('Add 12 plates');
    expect(taps).toEqual(['Choose models', 'Add']);
    const add = http.expectOne(QUEUE);
    expect(add.request.body).toMatchObject({ model_id: 'nas', mode: 'reuse', sets: 1 });
    expect(add.request.headers.get('Idempotency-Key')).toBeTruthy();
    http.expectNone(PRINTED);
    http.expectNone(ADD);
    add.flush({
      item_id: 'q',
      project_id: 'p',
      run_ids: Array.from({ length: 12 }, (_, i) => String(i)),
      missing_part_ids: [],
      state: 'queued',
      reasons: [],
      undo: { kind: 'planner', id: 'event' },
      version: 1,
    });
    await settle();
    await answer(http, QUEUE + '/forecast', {
      basis: 'one',
      rows: Array.from({ length: 12 }, (_, i) => ({
        item_id: 'q',
        run_id: String(i),
        state: i < 8 ? 'ready' : 'waiting',
        reasons:
          i < 8 ? [] : [i < 10 ? 'need slicing' : i === 10 ? 'waits for fit' : 'needs filament'],
      })),
    });
    expect(text()).toContain(
      '12 plates · 8 ready · 2 need slicing · 1 waits for fit · 1 needs filament',
    );
    await press('Undo');
    http.expectOne('/api/v1/planner/undo/event').flush({ detail: 'Taken out.' });
    await settle();
    expect(text()).toContain('Taken out.');
  });

  it('saves a wish without a file in one tap inside the picker', async () => {
    await showList([{ ...model('lid', 'Lid'), plates: 0, can_be_added: false }]);
    await press('Add to queue');
    http.expectOne(QUEUE).flush({
      item_id: 'q',
      project_id: null,
      run_ids: [],
      missing_part_ids: ['lid'],
      state: 'waiting',
      reasons: ['Needs a file.'],
      version: 1,
    });
    await settle();
    expect(text()).toContain('Needs a file.');
    expect(text()).not.toContain('0 plates');
  });

  it('looks up an unanswered tap without adding a second set', async () => {
    const { queue } = makeQuickFixtures();
    await showList([model('a', 'Guard')]);
    await press('Add 1 plate');
    const write = http.expectOne(QUEUE);
    const key = write.request.headers.get('Idempotency-Key');
    write.error(new ProgressEvent('error'));
    await settle();
    expect(text()).toContain('No answer yet');
    expect(text()).not.toContain('In your queue');
    await press('Check again');
    http.expectNone((req) => req.url === QUEUE && req.method === 'POST');
    await answer(http, `/api/v1/system/saves/${key}/outcome`, { state: 'done', result: queue });
    expect(text()).toContain('In your queue');
    expect(text()).toContain('Needs slicing');
  });

  it('leaves earlier pieces free, then uses the reviewed count in two taps', async () => {
    const { queue } = makeQuickFixtures();
    await showList([model('nas', 'Enclosure', true)]);
    await press('Add 1 plate');
    await answer(http, QUEUE, queue);
    http.expectNone(PRINTED);
    await press('Change');
    await answer(http, PRINTED, {
      questions: [{ revision_id: 'rail', pieces: 3, is_in_use: true }],
    });
    await press('Use 3 earlier pieces');
    expect(http.expectOne(QUEUE + '/' + queue.item_id).request.body).toEqual({
      version: queue.version,
      operation: 'reuse_pieces',
      basis: 'rail:3',
    });
  });

  it('explains an empty bulk selection at the choices and button', async () => {
    await showList([model('a', 'Guard')]);
    await press('Add models');
    const page = fixture.nativeElement as HTMLElement;
    expect(page.querySelector('.err-t')?.textContent).toBe('Choose a model.');
    expect(page.querySelector('app-submit-summary button')?.textContent?.trim()).toBe(
      'Choose a model.',
    );
    expect(document.activeElement).toBe(page.querySelector('input[type=checkbox]'));
    http.expectNone(ADD);
    http.expectNone(QUEUE);
  });

  it('stores nothing until the button, then adds all ticked models at once', async () => {
    await showList([model('guard', 'Fan guard')]);
    await tick();

    http.expectNone(ADD);

    await press('Add with details');

    const add = http.expectOne(ADD);

    expect(add.request.body.models).toEqual([
      { model_id: 'guard', sets: 1, parts: [], printed_before: [], is_another_one: false },
    ]);
    add.flush({ project_ids: ['p1'], has_accepted_plan: true });
    await settle();
  });

  it('keeps three typed sets after a conflict and adds them separately only on request', async () => {
    await showList([{ ...model('guard', 'Fan guard'), is_in_plan: true }]);
    await tick();
    const sets = document.querySelector<HTMLInputElement>('input[role=spinbutton]')!;
    sets.value = '3';
    sets.dispatchEvent(new Event('input', { bubbles: true }));
    await settle();
    await press('Add 1 model');
    const add = http.expectOne(QUEUE);
    expect(add.request.body).toMatchObject({ sets: 3, mode: 'reuse' });
    const message = 'Already queued for 1 set. Add 3 more as a separate build?';
    add.flush(problemBody('queue_sets', 409, message, [{ field: 'sets', message }]), {
      status: 409,
      statusText: 'Conflict',
    });
    await settle();
    expect(sets.isConnected).toBe(true);
    expect(sets.value).toBe('3');
    expect(sets.getAttribute('aria-invalid')).toBe('true');
    expect(document.activeElement).toBe(sets);
    expect(document.querySelector('app-submit-summary button')?.textContent?.trim()).toBe(message);
    expect(text()).not.toContain('View queue');
    http.expectNone(QUEUE);
    await press('Add 3 more sets');
    const extra = http.expectOne(QUEUE);
    expect(extra.request.body).toMatchObject({ model_id: 'guard', sets: 3, mode: 'another_set' });
    extra.flush(makeQuickFixtures().queue);
    await settle();
    expect(text()).toContain('View queue');
  });

  it('adds nothing while the question about printed pieces is open', async () => {
    await showList([model('nas', 'NAS enclosure', true)]);
    await tick();
    await press('Parts, copies and colours');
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
    // Quick rule 2 makes this optional. An explicit choice still goes to the detailed route.
    http.expectNone(ADD);
    expect(text()).toContain('Yes, use them');

    [...document.querySelectorAll<HTMLInputElement>('input[type=radio]')][0].click();
    await settle();

    expect(text()).toContain('1 already printed, none to print');

    await press('Add 1 model');

    expect(http.expectOne(ADD).request.body.models[0].printed_before).toEqual([
      { revision_id: 'frame-1', use_them: true, offered: 1 },
    ]);
  });

  it('keeps earlier pieces unassigned when the detailed choice is left open', async () => {
    await showList([model('nas', 'Enclosure', true)]);
    await tick();
    await press('Parts, copies and colours');
    await answer(http, '/api/v1/library/models/nas', {
      name: 'Enclosure',
      parts: [part('frame', 'Frame'), part('rail', 'Rail')],
    });
    // The optional read may still be in flight.
    await press('Add 1 model');
    expect(http.expectOne(ADD).request.body.models[0].printed_before).toEqual([]);
  });

  it('keeps a second selection when the first row is refused', async () => {
    await showList([model('a', 'Guard'), model('b', 'Lid')]);
    for (const box of document.querySelectorAll<HTMLInputElement>('input[type=checkbox]')) {
      box.click();
    }
    await settle();
    await press('Add 2 models');
    const first = http.expectOne(QUEUE);
    expect(first.request.body.model_id).toBe('a');
    first.flush(
      { code: 'gone', status: 404, detail: 'The guard was deleted.', about_key: true },
      { status: 404, statusText: 'Missing' },
    );
    await settle();
    expect(http.expectOne(QUEUE).request.body.model_id).toBe('b');
    expect(text()).toContain('The guard was deleted.');
  });

  it('sends a new key when the same choice goes out again after a refusal', async () => {
    await showList([model('guard', 'Fan guard')]);
    await tick();
    await press('Add 1 model');

    const first = http.expectOne(QUEUE);

    first.flush(
      { code: 'request_closed', detail: 'Closed.', status: 409, about_key: true },
      { status: 409, statusText: 'Refused' },
    );
    await settle();
    await press('Add 1 model');

    const second = http.expectOne(QUEUE);

    expect(second.request.headers.get('Idempotency-Key')).not.toBe(
      first.request.headers.get('Idempotency-Key'),
    );
  });

  it('asks which parts to print when one of two parts has no file', async () => {
    await showList([model('nas', 'NAS bracket', true)]);
    await tick();
    await press('Parts, copies and colours');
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

it('keeps the count next to its queue status', () =>
  expect(waitingWords(5, 'complete')).toBe('5 complete'));
