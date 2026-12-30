import { Component, signal } from '@angular/core';
import { provideRouter } from '@angular/router';
import { TestBed } from '@angular/core/testing';

import { ApiProblem } from '../../../../core/api/problem';
import { quickFixtures } from '../../../../core/api/quick-fixtures';
import { SubmitFeedback } from './submit-feedback';
import { SubmitFeedbackDirective } from './submit-feedback-directive';
import { SubmitFieldDirective } from './submit-field-directive';
import { SubmitSummary } from './submit-summary';

@Component({
  imports: [SubmitFeedbackDirective, SubmitFieldDirective, SubmitSummary],
  template: `
    <form [appSubmitFeedback]="feedback">
      <section appSubmitField="spool" [submitReveal]="reveal">
        <button type="button" hidden>Old picker</button>

        @if (more()) {
          <button type="button" id="picker" (click)="chosen.set(true)">Pick</button>
        }
      </section>

      @for (id of rows(); track id) {
        <input [appSubmitField]="'lines.' + id + '.grams'" [id]="id" aria-describedby="unit" />
      }

      <section appSubmitField="weighing" submitTarget="input[type=radio]">
        <input type="radio" />
        <input appSubmitField="weight" id="weight" />
      </section>

      <span id="unit">Grams</span>
      <textarea></textarea>
      <app-submit-summary [feedback]="feedback" />
      <button type="submit">Save</button>
    </form>
  `,
})
class Host {
  readonly more = signal(false);
  readonly chosen = signal(false);
  readonly rows = signal(['blue', 'green', 'red']);
  readonly reveal = () => this.more.set(true);
  readonly revision = signal(0);
  readonly validate = vi.fn(() =>
    this.chosen()
      ? []
      : [
          { field: 'spool', message: 'Choose a spool.' },
          { field: 'lines.blue.grams', message: 'Enter the weight on the scale.' },
        ],
  );
  readonly send = vi.fn(async (_tokens: string[]) => {});
  readonly feedback = new SubmitFeedback({
    validate: this.validate,
    submit: this.send,
    rows: () => ({ lines: this.rows() }),
    revision: this.revision,
  });
}

async function setup() {
  TestBed.configureTestingModule({ providers: [provideRouter([])] });
  const fixture = TestBed.createComponent(Host);
  const page = fixture.nativeElement as HTMLElement;
  await fixture.whenStable();

  return {
    fixture,
    page,
    host: fixture.componentInstance,
    save: page.querySelector<HTMLButtonElement>('[type=submit]')!,
    summary: page.querySelector('app-submit-summary')!,
  };
}

it('1 tap reveals the first picker and lists both reasons without posting or repeating speech', async () => {
  const { host, fixture, page, save, summary } = await setup();
  save.click();
  await fixture.whenStable();

  const picker = page.querySelector<HTMLButtonElement>('#picker')!;
  expect(document.activeElement).toBe(picker);
  expect(host.validate).toHaveBeenCalledTimes(1);
  expect(host.send).not.toHaveBeenCalled();
  expect(summary.querySelectorAll('button')).toHaveLength(2);
  expect(summary.textContent).toContain('Choose a spool.');
  expect(page.querySelector('#blue')!.getAttribute('aria-describedby')).toContain('unit');
  const announcement = summary.querySelector('[aria-live]')!.textContent;

  summary.querySelectorAll('button')[1].click();
  await fixture.whenStable();
  expect(document.activeElement?.id).toBe('blue');
  picker.click();
  await fixture.whenStable();
  expect(summary.querySelectorAll('button')).toHaveLength(0);
  expect(page.querySelector('#blue')!.getAttribute('aria-describedby')).toBe('unit');
  expect(document.activeElement?.id).toBe('blue');
  expect(summary.querySelector('[aria-live]')!.textContent).toBe(announcement);
});

it('uses the submitted order for a late refusal and clears just the edited row', async () => {
  const { host, fixture, page, save, summary } = await setup();
  host.chosen.set(true);
  host.send.mockImplementationOnce(async () => {
    host.rows.set(['red', 'blue', 'green']);
    throw ApiProblem.fromBody({
      code: 'invalid_input',
      errors: [
        { field: 'lines.2.grams', message: 'Enter grams for red.' },
        { field: 'lines.0.grams', message: 'Check blue.' },
      ],
    });
  });
  save.click();
  await fixture.whenStable();

  const red = page.querySelector<HTMLInputElement>('#red')!;
  expect(document.activeElement).toBe(red);
  expect(red.getAttribute('aria-invalid')).toBe('true');
  red.value = '12,345';
  red.dispatchEvent(new Event('input', { bubbles: true }));
  await fixture.whenStable();
  expect(red.value).toBe('12,345');
  expect(red.hasAttribute('aria-invalid')).toBe(false);
  expect(summary.textContent).toContain('Check blue.');
  expect(summary.querySelectorAll('button')).toHaveLength(1);
  expect(summary.querySelector('button')!.textContent).toContain('Check blue.');
});

it('editing a weight leaves the unanswered weighing question in place', async () => {
  const { host, fixture, page, save, summary } = await setup();
  host.chosen.set(true);
  host.send.mockRejectedValueOnce(
    ApiProblem.fromBody({
      code: 'invalid_input',
      errors: [
        { field: 'weighing', message: 'Choose an answer.' },
        { field: 'weight', message: 'Check the weight.' },
      ],
    }),
  );
  save.click();
  await fixture.whenStable();
  page.querySelector('#weight')!.dispatchEvent(new Event('input', { bubbles: true }));
  await fixture.whenStable();
  expect(summary.querySelectorAll('button')).toHaveLength(1);
  expect(summary.querySelector('button')!.textContent).toContain('Choose an answer.');
});

it('Enter, Ctrl and Cmd with Enter, and 2 rapid taps use one submission path', async () => {
  const { host, page, save, fixture } = await setup();
  host.chosen.set(true);
  const enter = (selector: string, modifiers: KeyboardEventInit = {}) => {
    const event = new KeyboardEvent('keydown', {
      bubbles: true,
      cancelable: true,
      key: 'Enter',
      ...modifiers,
    });
    page.querySelector(selector)!.dispatchEvent(event);
  };

  enter('textarea');
  expect(host.send).not.toHaveBeenCalled();
  enter('input');
  await fixture.whenStable();
  enter('textarea', { ctrlKey: true });
  await fixture.whenStable();
  enter('textarea', { metaKey: true });
  await fixture.whenStable();
  save.click();
  save.click();
  await fixture.whenStable();
  expect(host.send).toHaveBeenCalledTimes(4);
});

it('1 tap warns, a second allows only that warning and an edit invalidates consent', async () => {
  const { host, save, summary, fixture } = await setup();
  host.chosen.set(true);
  const warn = () =>
    ApiProblem.fromBody({
      code: 'over',
      context: { issues: [quickFixtures.warning] },
    })!;
  host.send.mockRejectedValueOnce(warn());
  save.click();
  await fixture.whenStable();
  expect(summary.textContent).toContain('Do it anyway');
  summary.querySelector('button')!.click();
  await fixture.whenStable();
  expect(host.send).toHaveBeenLastCalledWith([quickFixtures.warning.token]);

  host.send.mockRejectedValueOnce(warn());
  save.click();
  await fixture.whenStable();
  host.revision.set(1);
  await fixture.whenStable();
  expect(summary.textContent).not.toContain('Do it anyway');
});

it('a second invalid tap announces again and scrolls the picker into the keyboard viewport', async () => {
  const { host, fixture, page, save } = await setup();
  save.click();
  await fixture.whenStable();
  const first = host.feedback.announcement();
  const picker = page.querySelector<HTMLButtonElement>('#picker')!;
  const scroll = vi.fn();
  picker.scrollIntoView = scroll;
  save.click();
  await fixture.whenStable();

  expect(host.feedback.announcement()).not.toBe(first);
  expect(scroll).toHaveBeenCalledWith({ block: 'center', inline: 'nearest' });
  expect(picker.getAttribute('aria-invalid')).toBe('true');
  expect(host.send).not.toHaveBeenCalled();
});

it.each([
  [401, 'not_signed_in', 'Sign in'],
  [507, 'disk_full', 'Free up space'],
  [503, 'unavailable', 'Try again'],
] as const)('1 tap leaves %s recovery at the action', async (status, code, label) => {
  const { host, fixture, save, summary } = await setup();
  host.chosen.set(true);
  host.send.mockRejectedValueOnce(
    new ApiProblem({ status, kind: 'problem', code, detail: 'The change was refused.' }),
  );
  save.click();
  await fixture.whenStable();

  expect(summary.textContent).toContain('The change was refused.');
  expect(summary.querySelector('a,button')!.textContent).toContain(label);
  if (status === 401 || status === 507)
    expect(summary.querySelector('a')?.getAttribute('href')).toBe(
      status === 401 ? '/sign-in' : '/storage',
    );
});

it('1 tap checks an unresolved key without making another write', async () => {
  const checkAgain = vi.fn();
  const send = vi.fn();
  const feedback = TestBed.runInInjectionContext(
    () => new SubmitFeedback({ noAnswer: () => true, checkAgain, submit: send }),
  );

  await feedback.submit();
  expect(checkAgain).toHaveBeenCalledTimes(1);
  expect(send).not.toHaveBeenCalled();
  expect(feedback.announcement()).toContain('No answer');
});

it('names an unmapped field without resending the same invalid answer', async () => {
  const { host, fixture, save, summary } = await setup();
  host.chosen.set(true);
  host.send.mockRejectedValueOnce(
    ApiProblem.fromBody({
      code: 'invalid_input',
      errors: [{ field: 'empty_weight', message: 'Enter a positive number.' }],
    }),
  );
  save.click();
  await fixture.whenStable();
  expect(summary.textContent).toContain('Check empty weight');
  expect(summary.textContent).not.toContain('Try again');
  expect(host.send).toHaveBeenCalledTimes(1);
});
