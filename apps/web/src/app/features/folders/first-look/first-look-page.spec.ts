import { HttpTestingController, TestRequest } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';

import { PendingSaves } from '../../../core/saves/pending-saves';
import {
  fakeSaving,
  forgetKeptSaves,
  problemBody,
  type FakeLookUps,
} from '../../../core/saves/save-testing';
import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import {
  CHANGED_ELSEWHERE,
  answer,
  button,
  dialogText,
  loseAnswer,
  press,
  setUpOrganise,
  toastText,
  type,
} from '../../library/select/organise-testing';
import { FirstLookPage } from './first-look-page';

const LOOK = '/api/v1/imports/folders/f/first-look';

const file = (name: string, role: string) => ({
  path: name,
  file_name: name,
  role,
  roles: ['part', 'revision', 'revision_in_use', 'leave_out'],
  part_name: 'Knob',
  revision_number: null,
  same_as: null,
});

const group = (key: string, name: string) => ({
  key,
  name,
  standing: 'ready',
  reasons: [],
  is_ticked: true,
  files: [file(`${key}-v1.stl`, 'revision'), file(`${key}-v2.stl`, 'revision_in_use')],
});

describe('FirstLookPage', () => {
  let http: HttpTestingController;
  let look: Record<string, unknown>;
  let fixture: ComponentFixture<FirstLookPage>;
  let lookUps: FakeLookUps;

  beforeEach(async () => {
    sessionStorage.clear();
    const saving = fakeSaving();

    lookUps = saving.lookUps;
    http = await setUpOrganise(saving.providers);
    vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);
    look = {
      folder_id: 'f',
      version: 1,
      state: 'ready',
      files_read: 4,
      files_total: 4,
      other_files: 0,
      collection: null,
      ready_to_add: 2,
      groups: {
        items: [group('knob', 'Knob'), group('clip', 'Clip')],
        total: 2,
        limit: 50,
        offset: 0,
      },
    };

    fixture = TestBed.createComponent(FirstLookPage);

    fixture.componentRef.setInput('folderId', 'f');
    document.querySelector('main')!.append(fixture.nativeElement);
    await answer(http, LOOK, look);
  });

  afterEach(() => {
    cleanUpPage();
    forgetKeptSaves();
  });

  /** Answers every read of the first look until none is asked any more. */
  async function read(): Promise<void> {
    for (let turn = 0; turn < 5; turn += 1) {
      await settle();

      for (const request of http.match((one) => one.method === 'GET' && one.url === LOOK)) {
        if (!request.cancelled) {
          request.flush(look);
        }
      }
    }
  }

  async function patches(): Promise<TestRequest[]> {
    await read();

    return http.match((request) => request.method === 'PATCH');
  }

  function saved(request: TestRequest): void {
    look = { ...look, version: (look['version'] as number) + 1 };
    request.flush(null, { status: 204, statusText: 'No Content' });
  }

  const box = (name: string): HTMLInputElement =>
    document.querySelector(`[aria-label="Add ${name}"]`)!;

  it('uses the singular for one file read and one file in a ready group', async () => {
    const knob = group('knob', 'Knob');

    look = {
      ...look,
      files_read: 1,
      files_total: 1,
      groups: {
        items: [{ ...knob, files: knob.files.slice(0, 1) }],
        total: 1,
        limit: 50,
        offset: 0,
      },
    };
    fixture.componentRef.setInput('folderId', 'one');
    await answer(http, '/api/v1/imports/folders/one/first-look', look);

    const words = (fixture.nativeElement as HTMLElement).textContent ?? '';

    expect(words).toContain('1 file read');
    expect(words).toContain('Ready, 1 file');
    expect(words).not.toContain('1 files');
  });

  it('saves two quick ticks one after the other, each with the newest version', async () => {
    box('Knob').click();
    box('Clip').click();

    const first = await patches();

    expect(first.length).toBe(1);
    expect(first[0].request.body.version).toBe(1);
    saved(first[0]);

    const second = await patches();

    expect(second.length).toBe(1);
    expect(second[0].request.body).toEqual({
      version: 2,
      groups: [{ key: 'clip', is_ticked: false }],
    });
  });

  it('ticks the box again when the choice is refused', async () => {
    box('Knob').click();

    const [request] = await patches();

    request.flush(CHANGED_ELSEWHERE, { status: 409, statusText: 'Refused' });
    await read();

    expect(box('Knob').checked).toBe(true);
    expect(toastText()).toContain('Your choice isn’t saved.');
  });

  it('shows the server’s tick when two clicks on one box both fail', async () => {
    box('Knob').click();
    box('Knob').click();

    for (let turn = 0; turn < 2; turn += 1) {
      const [request] = await patches();

      request.flush(CHANGED_ELSEWHERE, { status: 409, statusText: 'Refused' });
    }

    await read();

    expect(box('Knob').checked).toBe(true);
  });

  /** Done, no answer, Close. */
  async function closeWithoutAnswer(): Promise<void> {
    await press('Change');
    await type('.cdk-overlay-container input', 'Big knob');
    await press('Done');

    const [version] = http.match((one) => one.method === 'GET' && one.url === LOOK);

    version.flush(look);
    await settle();
    await loseAnswer(http, LOOK);
    await press('Close');
  }

  async function refuseLater(): Promise<void> {
    lookUps.answer = {
      state: 'refused',
      result: null,
      problem: problemBody('changed_elsewhere', 409, 'It was changed on another device.'),
    };
    await TestBed.inject(PendingSaves).lookUpNow();
    await settle();
  }

  it('keeps the choice of a closed dialog when it is refused later, to open again', async () => {
    await closeWithoutAnswer();
    await refuseLater();

    const [thing] = TestBed.inject(PendingSaves).unsaved();

    expect(thing.name).toBe('your choice for Knob');

    thing.reopen();
    expect(TestBed.inject(Router).navigateByUrl).toHaveBeenCalledWith(
      '/folders/f/first-look?group=knob',
    );

    fixture.componentRef.setInput('group', 'knob');
    await settle();

    const name = document.querySelector('.cdk-overlay-container input') as HTMLInputElement;

    expect(name.value).toBe('Big knob');
    expect(dialogText()).toContain('It was changed on another device.');
    expect(TestBed.inject(PendingSaves).unsaved()).toEqual([]);
  });

  const joinSelect = (): HTMLSelectElement =>
    [...document.querySelectorAll<HTMLSelectElement>('.cdk-overlay-container select')].at(-1)!;

  async function joinWithClipAndOpenAgain(): Promise<void> {
    await press('Change');
    joinSelect().value = 'clip';
    joinSelect().dispatchEvent(new Event('change'));
    await press('Done');

    const [version] = http.match((one) => one.method === 'GET' && one.url === LOOK);

    version.flush(look);
    await settle();
    await loseAnswer(http, LOOK);
    await press('Close');
    await refuseLater();
    await read();
  }

  async function openAgain(): Promise<void> {
    fixture.componentRef.setInput('group', 'knob');
    await settle();
  }

  it('shows the kept join, which can be taken back', async () => {
    await joinWithClipAndOpenAgain();
    await openAgain();

    expect(joinSelect().selectedOptions[0].textContent!.trim()).toBe('Clip');

    joinSelect().value = '';
    joinSelect().dispatchEvent(new Event('change'));
    await press('Done');

    const [request] = await patches();

    expect(request.request.body.groups[0].join_with).toBeUndefined();
  });

  it('names the kept join when that model isn’t on the page any more', async () => {
    await joinWithClipAndOpenAgain();
    look = {
      ...look,
      groups: { items: [group('knob', 'Knob')], total: 1, limit: 50, offset: 0 },
    };
    fixture.componentInstance['look'].reload();
    await read();
    await openAgain();

    expect(joinSelect().selectedOptions[0].textContent!.trim()).toBe('Clip');
  });

  it('says why a group needs the owner', async () => {
    look = {
      ...look,
      groups: {
        items: [{ ...group('knob', 'Knob'), standing: 'needs_you', reasons: ['which_revision'] }],
        total: 1,
        limit: 50,
        offset: 0,
      },
    };
    fixture.componentInstance['look'].reload();
    await read();

    expect(fixture.nativeElement.textContent).toContain('It isn’t clear which version you use.');
  });

  it('adds only after the choice before it is saved, with its version', async () => {
    box('Knob').click();
    button('Add 2 models').click();
    await read();
    http.expectNone(`${LOOK}/add`);

    const [request] = await patches();

    saved(request);
    look = { ...look, ready_to_add: 1, groups: { items: [group('clip', 'Clip')], total: 1 } };
    await read();

    expect(http.expectOne(`${LOOK}/add`).request.body).toEqual({ version: 2, groups: ['clip'] });
  });

  it('doesn’t say that nothing was added when there is no answer', async () => {
    await press('Add 2 models');
    await read();
    await loseAnswer(http, `${LOOK}/add`);

    expect(toastText()).toContain('No answer about adding your models. It may have worked.');
    expect(toastText()).not.toContain('Nothing was added');
    expect((button('Add 2 models') as HTMLButtonElement).disabled).toBe(true);
  });

  it('keeps the dialog with the reason when Done is refused', async () => {
    await press('Change');
    await press('Done');

    const [request] = await patches();

    request.flush(CHANGED_ELSEWHERE, { status: 409, statusText: 'Refused' });
    await read();

    expect(dialogText()).toContain('It was changed on another device.');
    expect(dialogText()).toContain('Name of the model');
  });

  it('takes "in use" from the other revision', async () => {
    await press('Change');

    const role = document.querySelector('.cdk-overlay-container select') as HTMLSelectElement;

    role.value = 'revision_in_use';
    role.dispatchEvent(new Event('change'));
    await press('Done');

    const [request] = await patches();
    const roles = request.request.body.groups[0].files.map((one: { role: string }) => one.role);

    expect(roles).toEqual(['revision_in_use', 'revision']);
  });
});
