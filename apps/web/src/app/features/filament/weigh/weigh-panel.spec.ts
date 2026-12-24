import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { fakeSaving, forgetKeptSaves } from '../../../core/saves/save-testing';
import { WeighPanel } from './weigh-panel';
import { preview, print, result } from './weigh-testing';

const SAVE_URL = '/api/v1/filament/spools/spool-b/weigh-ins';

describe('WeighPanel', () => {
  let fixture: ComponentFixture<WeighPanel>;
  let http: HttpTestingController;

  const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
  const element = () => fixture.nativeElement as HTMLElement;
  const weight = () => element().querySelector<HTMLInputElement>('#weigh-weight')!;

  async function settle(ms = 0): Promise<void> {
    await wait(ms);
    fixture.detectChanges();
    await fixture.whenStable();
  }

  async function type(value: string): Promise<void> {
    weight().value = value;
    weight().dispatchEvent(new Event('input'));
    await settle(600);
  }

  function press(label: string): void {
    const buttons = [...element().querySelectorAll('button')];

    buttons.find((button) => button.textContent?.trim().startsWith(label))!.click();
  }

  async function answerPreview(body: ReturnType<typeof preview>): Promise<void> {
    http.expectOne(`${SAVE_URL}/preview`).flush(body);
    await settle();
  }

  beforeEach(async () => {
    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        provideHttpClient(),
        provideHttpClientTesting(),
        ...fakeSaving().providers,
      ],
    });
    http = TestBed.inject(HttpTestingController);
    fixture = TestBed.createComponent(WeighPanel);
    fixture.componentRef.setInput('spoolId', 'spool-b');
    await settle();
  });

  afterEach(forgetKeptSaves);

  it('sends the answer together with the prints that the page showed', async () => {
    const running = print();
    const asked = preview({ question: 'print_running', prints: [running] });

    await type('356');
    await answerPreview(asked);

    element().querySelectorAll<HTMLInputElement>('input[type=radio]')[1].click();
    await settle(600);
    await answerPreview(preview({ question: null, prints: [running] }));
    press('Save weight');
    await settle();

    const request = http.expectOne(SAVE_URL).request;

    expect(request.headers.get('Idempotency-Key')).toBeTruthy();
    expect(request.body).toMatchObject({
      gross_g: '356',
      when: 'after_start',
      seen_question: 'print_running',
      seen_attempt_id: running.attempt_id,
      seen_attempt_ids: [running.attempt_id],
    });
  });

  it('shows the question that came up meanwhile and keeps the weight', async () => {
    await type('356');
    await answerPreview(preview());
    press('Save weight');
    await settle();

    const changed = preview({ question: 'unconfirmed_prints', prints: [print()] });

    http.expectOne(SAVE_URL).flush(
      {
        code: 'question_changed',
        detail: 'Another question.',
        context: { preview: changed },
        about_key: true,
      },
      { status: 409, statusText: 'Conflict' },
    );
    await settle();

    expect(weight().value).toBe('356');
    expect(element().textContent).toContain('1 print used this spool');
    expect(element().textContent).not.toContain('isn’t saved');

    press('Save weight');
    await settle();

    expect(http.expectOne(SAVE_URL).request.body).toMatchObject({
      seen_question: 'unconfirmed_prints',
      seen_attempt_ids: ['print-1'],
    });
  });

  it('asks the server again when it says that no print is measured', async () => {
    await type('356');
    await answerPreview(preview());
    press('Save weight');
    await settle();

    http
      .expectOne(SAVE_URL)
      .flush(
        { code: 'print_not_measured', detail: 'No print measured.', about_key: true },
        { status: 409, statusText: 'Conflict' },
      );
    await settle(600);

    expect(weight().value).toBe('356');
    await answerPreview(preview());
  });

  it('does not save without a weight, and says so', async () => {
    press('Save weight');
    await settle();

    expect(element().textContent).toContain('Enter the weight.');
    http.expectNone(SAVE_URL);
  });

  it('reports the stored weighing and is done', async () => {
    const saved: unknown[] = [];
    let isFinished = false;

    fixture.componentInstance.saved.subscribe((value) => saved.push(value));
    fixture.componentInstance.finished.subscribe(() => (isFinished = true));

    await type('356');
    await answerPreview(preview());
    press('Save weight');
    await settle();
    http.expectOne(SAVE_URL).flush(result());
    await settle();

    expect(saved).toHaveLength(1);
    expect(isFinished).toBe(true);
  });
});
