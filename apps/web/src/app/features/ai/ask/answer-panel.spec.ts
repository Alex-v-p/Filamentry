import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Component, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';

import { AiState } from '../../../core/ai/ai-state';
import { Ask, Question } from '../../../core/ai/ask';
import { fakeSaving } from '../../../core/saves/save-testing';
import { ShellSearch } from '../../../core/shell/shell-search';
import {
  cleanUpPage,
  press,
  setUpSurfaces,
  settle,
} from '../../../shared/ui/surface/surface-testing';
import { ChangeActions, LibraryChange } from '../changes/change-actions';
import { AnswerPanel } from './answer-panel';

const RUN_ID = '10000000-0000-4000-8000-000000000001';
const QUESTION = '/api/v1/ai/questions';
const WORDS = 'Which revision fit?';

const RUN: Question = {
  answer: null,
  asked_at: '2026-01-15T17:00:00Z',
  candidates: [],
  change: null,
  doing: null,
  filters: null,
  finished_at: '2026-01-15T17:00:01Z',
  is_subject_chosen: false,
  longest_wait_s: null,
  model_name: null,
  outcome: 'no_answer',
  print_check: null,
  question: WORDS,
  questions_before: null,
  refused_printer_command: false,
  run_id: RUN_ID,
  sample: false,
  status: 'failed',
  subject: null,
  subject_from: null,
};

@Component({ selector: 'app-answer-test-page', template: '' })
class TestPage {}

async function openPanel() {
  const saving = fakeSaving();
  const available = signal(true);
  const refresh = vi.fn(() => available.set(false));
  const closeChange = vi.fn(async () => undefined);
  const changes = { open: vi.fn(() => closeChange) };

  TestBed.configureTestingModule({ providers: [provideHttpClient(), provideHttpClientTesting()] });
  await setUpSurfaces({
    routes: [{ path: '', component: TestPage }],
    providers: [
      ...saving.providers,
      { provide: AiState, useValue: { answers: available, refresh } },
      { provide: ChangeActions, useValue: changes },
    ],
  });

  const fixture = TestBed.createComponent(AnswerPanel);
  fixture.detectChanges();

  return {
    api: TestBed.inject(HttpTestingController),
    ask: TestBed.inject(Ask),
    router: TestBed.inject(Router),
    search: TestBed.inject(ShellSearch),
    available,
    refresh,
    lookUps: saving.lookUps,
    closeChange,
    text: () => (fixture.nativeElement as HTMLElement).textContent ?? '',
  };
}

describe('the answer panel', () => {
  afterEach(() => cleanUpPage());

  it('keeps the question and checks availability when the node goes quiet (D8.9)', async () => {
    const page = await openPanel();

    page.ask.open(WORDS);
    await settle();
    const start = page.api.expectOne({ method: 'POST', url: QUESTION });

    expect(start.request.body.question).toBe(WORDS);
    expect(start.request.headers.has('Idempotency-Key')).toBe(true);

    start.flush(RUN);
    await settle();

    expect(page.router.url).toContain(`answer=${RUN_ID}`);
    expect(page.text()).toContain('The AI node doesn’t answer');
    expect(page.search.text()).toBe(WORDS);
    expect(page.refresh).toHaveBeenCalledOnce();
    expect(page.text()).not.toContain('Try again');

    page.ask.open(WORDS);
    await settle();
    page.api.expectNone({ method: 'POST', url: QUESTION });
  });

  it.each([
    { label: 'words only', additional: [] },
    { label: 'words and material', additional: [{ name: 'material', values: ['PETG'] }] },
  ])(
    'opens a library search from the question with $label',
    async ({ additional }) => {
      const page = await openPanel();
      const question = 'Find the PETG brackets in my collection';

      page.ask.open(question);
      await settle();

      const start = page.api.expectOne({ method: 'POST', url: QUESTION });

      expect(start.request.body.question).toBe(question);
      expect(start.request.urlWithParams).toBe(QUESTION);

      start.flush({
        ...RUN,
        question,
        status: 'succeeded',
        outcome: 'filters',
        filters: {
          filters: [{ name: 'q', values: ['brackets'] }, ...additional],
          taken_for: [],
          unused_words: [],
        },
      });
      await settle();

      const address = page.router.parseUrl(page.router.url).queryParamMap;

      expect(address.get('q')).toBe('brackets');
      expect(address.get('material')).toBe(additional.length ? 'PETG' : null);
      expect(address.get('question')).toBe(RUN_ID);
      expect(address.has('answer')).toBe(false);
      expect(decodeURIComponent(page.router.url)).not.toContain(question);
    },
  );

  it('offers to check an unanswered question using its original request key', async () => {
    const page = await openPanel();
    page.ask.open(WORDS);
    await settle();

    const start = page.api.expectOne({ method: 'POST', url: QUESTION });
    const key = start.request.headers.get('Idempotency-Key');
    expect(key).toBeTruthy();
    start.flush(null, { status: 503, statusText: 'Service Unavailable' });
    await settle();

    expect(page.text()).toContain('No answer. Your question may have been sent.');
    expect(page.text()).not.toContain('Making an answer');
    const lookupsBefore = page.lookUps.asked.length;
    const check = [...document.querySelectorAll<HTMLButtonElement>('.ai-answer button')].find(
      (button) => button.textContent?.includes('Check again'),
    );
    expect(check).toBeDefined();

    page.lookUps.answer = { state: 'done', result: { run_id: RUN_ID } };
    check?.click();
    await settle();

    expect(page.lookUps.asked.slice(lookupsBefore)).toEqual([key]);
    page.api.expectNone({ method: 'POST', url: QUESTION });
    page.api.expectOne({ method: 'GET', url: `${QUESTION}/${RUN_ID}` }).flush(RUN);
    await settle();

    expect(page.router.url).toContain(`answer=${RUN_ID}`);
    expect(page.text()).not.toContain('Your question may have been sent');
  });

  it('keeps an existing answer readable with AI off and closes on Escape', async () => {
    const page = await openPanel();
    page.available.set(false);
    await page.router.navigateByUrl(`/?answer=${RUN_ID}`);
    await settle();

    page.api.expectOne(`${QUESTION}/${RUN_ID}`).flush({
      ...RUN,
      status: 'succeeded',
      outcome: 'answer',
      answer: {
        title: [{ type: 'text', text: 'Revision B fit' }],
        sentences: [],
        sources: [{ kind: 'note', id: null, line: [{ type: 'text', text: 'Print note' }] }],
        not_known: [],
        amounts: [],
        warnings: [],
        main_link: null,
        other_link: null,
        text_by: 'app',
      },
    });
    await settle();

    expect(page.text()).toContain('Revision B fit');
    expect(page.text()).not.toContain('Ask again');
    expect(page.text()).not.toContain('Not known');

    press('Escape');
    await settle();

    expect(page.router.url).toBe('/');
    page.api.expectNone({ method: 'POST', url: QUESTION });
  });

  it('asks before Escape closes a renamed change (D8.26)', async () => {
    const page = await openPanel();
    const change: LibraryChange = {
      id: 'change',
      run_id: RUN_ID,
      state: 'open',
      sort: 'new_collection',
      name: 'Cables',
      collection: null,
      same_name: null,
      sample: false,
      items: [{ model_id: 'clip', name: 'Cable clip', is_demo: false, is_removed: false }],
      made_at: RUN.asked_at,
      ends_at: '2026-01-16T17:00:00Z',
      decided_at: null,
    };

    await page.router.navigateByUrl(`/?answer=${RUN_ID}`);
    await settle();
    page.api.expectOne(`${QUESTION}/${RUN_ID}`).flush({
      ...RUN,
      status: 'succeeded',
      outcome: 'change',
      change,
    });
    await settle();

    const name = document.querySelector<HTMLInputElement>('.ai-answer input[type="text"]');
    expect(name).not.toBeNull();
    name!.value = 'Network';
    name!.dispatchEvent(new Event('input', { bubbles: true }));
    press('Escape');
    await settle();

    expect(document.body.textContent).toContain('Leave without saving?');
    expect(page.closeChange).not.toHaveBeenCalled();

    const dialogButtons = document.querySelectorAll<HTMLButtonElement>('.cdk-overlay-pane button');
    const discard = [...dialogButtons].find((button) =>
      button.textContent?.includes('Discard changes'),
    );
    expect(discard).toBeDefined();
    discard?.click();
    await settle();

    expect(page.closeChange).toHaveBeenCalledOnce();
    expect(page.router.url).toBe('/');
  });

  it('uses Enter for word search without starting a question', async () => {
    const page = await openPanel();
    page.search.setText(WORDS);
    page.search.submit();
    await settle();
    page.api.expectNone({ method: 'POST', url: QUESTION });
  });
});
