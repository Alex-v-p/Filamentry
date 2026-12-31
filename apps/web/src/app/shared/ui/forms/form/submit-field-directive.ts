import {
  DestroyRef,
  Directive,
  ElementRef,
  afterEveryRender,
  computed,
  effect,
  inject,
  input,
} from '@angular/core';

import { nextId } from '../fields/next-id';
import { SUBMIT_HOST } from './submit-feedback';

const CONTROLS =
  'input:not([type=hidden]), textarea, select, button, [role=radio], [role=combobox]';

/** Attach to the field, or to an always-rendered wrapper when its control lives inside More. */
@Directive({
  selector: '[appSubmitField]',
  exportAs: 'appSubmitField',
  host: { '(input)': 'changed($event)', '(change)': 'changed($event)' },
})
export class SubmitFieldDirective {
  readonly key = input.required<string>({ alias: 'appSubmitField' });
  readonly reveal = input<() => void>(() => {}, { alias: 'submitReveal' });
  readonly typedError = input<string | null>(null, { alias: 'submitTypedError' });
  readonly target = input(CONTROLS, { alias: 'submitTarget' });

  private readonly host = inject(SUBMIT_HOST, { optional: true });
  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
  private readonly id = nextId('submit-error');
  readonly message = computed(() => this.host?.feedback()?.message(this.key()) ?? null);

  /** FieldBase draws its own message, including any typed parsing error. */
  framed = false;

  constructor() {
    const destroy = inject(DestroyRef);
    effect((cleanup) => {
      const feedback = this.host?.feedback();
      if (feedback) {
        cleanup(
          feedback.register({
            key: this.key,
            typedError: this.typedError,
            reveal: () => this.expand(),
            control: () => this.control(),
          }),
        );
      }
    });

    // A picker can be replaced while its message stays the same. Reconnect after rendering it.
    let attached: HTMLElement | null = null;
    let message: string | null = null;
    let detach: (() => void) | undefined;

    afterEveryRender(() => {
      if (this.framed) {
        return;
      }

      const text = this.message();
      const control = text ? this.control() : null;
      if (attached === control && text === message) {
        return;
      }

      detach?.();
      attached = control;
      message = text;
      detach = text ? this.describe(control, text) : undefined;
    });
    destroy.onDestroy(() => detach?.());
  }

  changed(event: Event): void {
    if (event.target instanceof Element && event.target.matches(this.target())) {
      this.host?.feedback()?.corrected(this.key());
    }
  }

  private expand(): void {
    this.reveal()();
    for (let box = this.element.parentElement; box; box = box.parentElement) {
      if (box instanceof HTMLDetailsElement) {
        box.open = true;
      }
    }
  }

  private describe(control: HTMLElement | null, message: string): () => void {
    const note = this.element.ownerDocument.createElement('span');
    note.id = this.id;
    note.className = 'err-t';
    note.textContent = message;
    if (this.element.matches('li, section, fieldset')) {
      this.element.append(note);
    } else {
      this.element.insertAdjacentElement('afterend', note);
    }

    if (!control) {
      return () => note.remove();
    }

    const wasInvalid = control.getAttribute('aria-invalid');
    const ids = control.getAttribute('aria-describedby');
    control.setAttribute('aria-invalid', 'true');
    control.setAttribute('aria-describedby', [ids, this.id].filter(Boolean).join(' '));

    return () => {
      note.remove();
      if (wasInvalid === null) {
        control.removeAttribute('aria-invalid');
      } else {
        control.setAttribute('aria-invalid', wasInvalid);
      }

      const rest = control
        .getAttribute('aria-describedby')
        ?.split(/\s+/)
        .filter((id) => id !== this.id);

      if (rest?.length) {
        control.setAttribute('aria-describedby', rest.join(' '));
      } else {
        control.removeAttribute('aria-describedby');
      }
    };
  }

  private control(): HTMLElement | null {
    const selector = this.target();
    const candidates = this.element.matches(selector)
      ? [this.element]
      : [...this.element.querySelectorAll<HTMLElement>(selector)];

    return candidates.find(visible) ?? null;
  }
}

function visible(control: HTMLElement): boolean {
  if (control.matches(':disabled, [aria-disabled=true], input[type=hidden]')) {
    return false;
  }

  for (let node: HTMLElement | null = control; node; node = node.parentElement) {
    if (node.matches('[hidden], [inert], [aria-hidden=true], details:not([open])')) {
      return false;
    }
    const style = getComputedStyle(node);
    if (style.display === 'none' || style.visibility === 'hidden') {
      return false;
    }
  }

  return true;
}
