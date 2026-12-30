import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';

import { PendingSaves } from '../../../core/saves/pending-saves';
import { NO_CONNECTION, fakeSaving } from '../../../core/saves/save-testing';
import {
  cleanUpPage,
  find,
  setUpSurfaces,
  settle,
} from '../../../shared/ui/surface/surface-testing';
import { ChangeActions, LibraryChange } from './change-actions';
import { ChangeForm } from './change-form';

const INITIAL: LibraryChange = {
  id: 'change',
  run_id: 'run',
  sort: 'new_collection',
  state: 'open',
  name: 'Cables',
  items: [
    { model_id: 'comb', name: 'Cable comb', is_removed: false, is_demo: false },
    { model_id: 'clip', name: 'Cable clip', is_removed: false, is_demo: false },
  ],
  collection: null,
  same_name: null,
  sample: false,
  made_at: '2026-01-15T17:00:00Z',
  ends_at: '2026-01-16T17:00:00Z',
  decided_at: null,
};
const SAVED: LibraryChange = {
  ...INITIAL,
  state: 'accepted',
  decided_at: '2026-01-15T17:00:01Z',
  collection: {
    type: 'link',
    kind: 'collection',
    id: 'cables',
    name: 'Cables',
    code: null,
    is_demo: false,
  },
};
const PATH = '/api/v1/ai/changes/change';

async function setup() {
  const saving = fakeSaving();
  const closePanel = vi.fn(async () => undefined);
  const actions = {
    open: vi.fn(() => closePanel),
    accepted: vi.fn(),
    dismiss: vi.fn(),
    read: vi.fn(() => of(SAVED)),
    turnDown: vi.fn<ChangeActions['turnDown']>(),
  };

  TestBed.configureTestingModule({ providers: [provideHttpClient(), provideHttpClientTesting()] });
  await setUpSurfaces({
    providers: [...saving.providers, { provide: ChangeActions, useValue: actions }],
  });

  const open = async (initial = INITIAL) => {
    const fixture = TestBed.createComponent(ChangeForm);
    fixture.componentRef.setInput('initial', initial);
    fixture.detectChanges();
    await settle();
    return fixture;
  };

  const fixture = await open();

  return {
    api: TestBed.inject(HttpTestingController),
    pending: TestBed.inject(PendingSaves),
    lookUps: saving.lookUps,
    closePanel,
    actions,
    open,
    fixture,
  };
}

function submit(): void {
  const button = [...document.querySelectorAll<HTMLButtonElement>('button')].find(
    (element) => element.type === 'submit' && element.textContent?.includes('Create with'),
  );

  expect(button).toBeDefined();
  button?.click();
}

function rename(name: string): void {
  const field = find('input[type="text"]') as HTMLInputElement;
  field.value = name;
  field.dispatchEvent(new Event('input', { bubbles: true }));
}

describe('a proposed library change', () => {
  afterEach(() => cleanUpPage());

  it('explains an empty selection on the action and focuses its first checkbox', async () => {
    const { api, fixture } = await setup();
    const models = fixture.nativeElement.querySelectorAll(
      'input[type="checkbox"]',
    ) as NodeListOf<HTMLInputElement>;
    models.forEach((box) => box.click());
    await settle();

    submit();
    await settle();

    expect(fixture.nativeElement.querySelector('app-submit-summary')?.textContent).toContain(
      'Select at least one model.',
    );
    expect(document.activeElement).toBe(models[0]);
    api.expectNone(`${PATH}/accept`);
  });
  it('reports a deliberate close without turning down the change (D8.26)', async () => {
    const page = await setup();

    expect(page.actions.open).toHaveBeenCalledWith(INITIAL.id);
    expect(page.closePanel).not.toHaveBeenCalled();

    page.fixture.componentInstance.end();

    expect(page.closePanel).toHaveBeenCalledOnce();
    expect(page.actions.turnDown).not.toHaveBeenCalled();
  });

  it('asks before turning down a renamed change and closes after success (D8.26)', async () => {
    const page = await setup();
    let finish!: () => void;

    page.actions.turnDown.mockImplementationOnce(
      (_change, done) =>
        new Promise((resolve) => {
          finish = () => {
            done();
            resolve('done');
          };
        }),
    );

    const decline = [...document.querySelectorAll('button')].find((button) =>
      button.textContent?.includes('Don’t change anything'),
    ) as HTMLButtonElement;
    rename('Network');
    decline.click();
    await settle();

    expect(document.body.textContent).toContain('Leave without saving?');
    expect(page.actions.turnDown).not.toHaveBeenCalled();
    const dialogButtons = document.querySelectorAll<HTMLButtonElement>('.cdk-overlay-pane button');
    const discard = [...dialogButtons].find((button) =>
      button.textContent?.includes('Discard changes'),
    );
    expect(discard).toBeDefined();
    discard?.click();
    await settle();

    expect(page.actions.turnDown).toHaveBeenCalledOnce();
    expect(page.closePanel).not.toHaveBeenCalled();
    page.fixture.componentInstance.end();
    expect(page.closePanel).not.toHaveBeenCalled();

    finish();
    await settle();

    expect(page.actions.dismiss).toHaveBeenCalledOnce();
    expect(page.closePanel).toHaveBeenCalledOnce();
    page.fixture.componentInstance.end();
    expect(page.closePanel).toHaveBeenCalledOnce();
  });

  it('keeps a different draft open when an earlier turn-down is confirmed', async () => {
    const page = await setup();
    let confirm!: () => void;

    page.actions.turnDown.mockImplementationOnce(async (_change, done) => {
      confirm = done;
      return 'no_answer';
    });

    const decline = [...document.querySelectorAll<HTMLButtonElement>('button')].find((button) =>
      button.textContent?.includes('Don’t change anything'),
    );
    expect(decline).toBeDefined();
    decline?.click();
    await settle();

    expect(page.fixture.componentInstance.noAnswer()).toBe(true);
    page.fixture.componentInstance.end();
    page.fixture.destroy();
    expect(page.closePanel).not.toHaveBeenCalled();

    const next = await page.open({ ...INITIAL, id: 'other-change', name: 'Labels' });
    rename('Workshop labels');
    confirm();
    await settle();

    expect(page.actions.dismiss).not.toHaveBeenCalled();
    const name = (next.nativeElement as HTMLElement).querySelector('input[type="text"]');
    expect((name as HTMLInputElement).value).toBe('Workshop labels');
  });

  it('requires activation of the approval button after editing the name', async () => {
    const page = await setup();
    rename('Network');
    const name = find('input[type="text"]');
    const enter = new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true });

    name.dispatchEvent(enter);
    await settle();

    expect(enter.defaultPrevented).toBe(true);
    page.api.expectNone(`${PATH}/accept`);

    submit();
    const approval = page.api.expectOne({ method: 'POST', url: `${PATH}/accept` });
    expect(approval.request.body.name).toBe('Network');
    approval.flush(SAVED);
    await settle();
  });

  it('looks up a lost reply using the same key and finishes once (D8.29)', async () => {
    const page = await setup();
    submit();
    submit();

    const request = page.api.expectOne(`${PATH}/accept`);
    const key = request.request.headers.get('Idempotency-Key');

    expect(key).toBeTruthy();
    expect(request.request.body).toEqual({
      name: 'Cables',
      model_ids: ['comb', 'clip'],
      collection_id: null,
    });

    request.flush(null, { status: 503, statusText: 'Service Unavailable' });
    await settle();
    expect(document.body.textContent).toContain('No answer. It may have worked.');

    page.lookUps.answer = { state: 'done' };
    await page.pending.lookUpNow();
    await settle();

    expect(page.lookUps.asked).toContain(key);
    expect(page.actions.accepted).toHaveBeenCalledExactlyOnceWith(SAVED, true, true);
    page.api.expectNone(`${PATH}/accept`);
  });

  it('keeps an unanswered save open and restores its name and boxes (D8.31)', async () => {
    const page = await setup();

    rename('Network');
    find('input[type="checkbox"]').click();
    await settle();
    submit();
    page.api
      .expectOne(`${PATH}/accept`)
      .flush(null, { status: 503, statusText: 'Service Unavailable' });
    await settle();

    expect(page.fixture.componentInstance.noAnswer()).toBe(true);
    page.fixture.componentInstance.end();
    page.fixture.destroy();
    expect(page.closePanel).not.toHaveBeenCalled();
    expect(page.pending.unsaved()).toHaveLength(0);

    page.lookUps.answer = NO_CONNECTION;
    await page.pending.lookUpNow();
    expect(page.pending.unsaved()).toHaveLength(0);
    expect(page.closePanel).not.toHaveBeenCalled();

    page.lookUps.answer = { state: 'closed' };
    await page.pending.lookUpNow();
    await settle();

    expect(page.pending.unsaved()[0].name).toBe('“Network”');
    await page.open();

    expect((find('input[type="text"]') as HTMLInputElement).value).toBe('Network');
    const boxes = [...document.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')];
    expect(boxes.map((box) => box.checked)).toEqual([false, true]);
  });
});
