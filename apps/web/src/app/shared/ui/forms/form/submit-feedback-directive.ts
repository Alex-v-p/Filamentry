import { Directive, input } from '@angular/core';

import { SUBMIT_HOST, SubmitFeedback } from './submit-feedback';

const OTHER_KEYS = new Set(['checkbox', 'radio', 'button', 'submit', 'file', 'reset']);

export function submitsOnEnter(event: KeyboardEvent): boolean {
  if (event.key !== 'Enter' || event.defaultPrevented || event.isComposing) {
    return false;
  }

  const target = event.target;
  if (
    target instanceof HTMLInputElement &&
    (target.matches('[role=combobox], [role=searchbox], input[type=search]') ||
      (target.form &&
        target.form !== event.currentTarget &&
        event.currentTarget instanceof Element &&
        event.currentTarget.contains(target.form)))
  )
    return false;
  return (
    (target instanceof HTMLInputElement && !OTHER_KEYS.has(target.type)) ||
    (target instanceof HTMLTextAreaElement && (event.ctrlKey || event.metaKey))
  );
}

@Directive({
  selector: '[appSubmitFeedback]',
  exportAs: 'appSubmitFeedback',
  providers: [{ provide: SUBMIT_HOST, useExisting: SubmitFeedbackDirective }],
  host: {
    novalidate: '',
    '(submit)': 'submit($event)',
    '(keydown)': 'key($event)',
  },
})
export class SubmitFeedbackDirective {
  readonly feedback = input.required<SubmitFeedback | null>({ alias: 'appSubmitFeedback' });

  protected key(event: KeyboardEvent): void {
    if (submitsOnEnter(event)) {
      this.submit(event);
    }
  }

  protected submit(event: Event): void {
    if (event.type === 'submit' && event.target !== event.currentTarget) return;
    const feedback = this.feedback();
    if (feedback && !event.defaultPrevented) {
      event.preventDefault();
      void feedback.submit();
    }
  }
}
