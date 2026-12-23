import { Signal, computed, signal } from '@angular/core';
import { form, validate } from '@angular/forms/signals';

import { areSamePassword, newPasswordMistake } from '../../core/auth/password-rules';
import type { components } from '../../core/api/generated/api';

export type SetupCodeKind = components['schemas']['SetupCodeKind'];

/** Where the code comes from, under its field. The browser never checks its length. */
export const CODE_HINT: Record<SetupCodeKind, string> = {
  log: '16 characters, from the server log or the reset command. Capitals count.',
  reset: 'Printed by the reset command. Capitals count.',
  fixed: 'The code from your installation settings. Capitals count.',
};

const WRONG_CODE: Record<SetupCodeKind, string> = {
  log: 'This code isn’t right. Check the capitals, or copy it from the server log again. It works once.',
  reset:
    'This code isn’t right. Check the capitals, or run the reset command again. It works once.',
  fixed: 'This code isn’t right. Check the capitals, or look in your installation settings.',
};

/**
 * The setup code and the new password, typed twice. Call in an injection context. Nothing of it is
 * ever stored in the browser.
 */
export function createSetupFields(codeKind: Signal<SetupCodeKind>) {
  const model = signal({ code: '', password: '', repeat: '' });

  const fields = form(model, (path) => {
    validate(path.code, ({ value }) =>
      value().trim() ? null : { kind: 'required', message: 'Fill in the setup code.' },
    );
    validate(path.password, ({ value }) => {
      const message = newPasswordMistake(value());

      return message ? { kind: 'length', message } : null;
    });
    validate(path.repeat, ({ value, valueOf }) =>
      areSamePassword(value(), valueOf(path.password))
        ? null
        : { kind: 'different', message: 'The two passwords are different. Type it again.' },
    );
  });

  /** The code the server refused, so that the mistake goes away once it is changed. */
  const refusedCode = signal<string | null>(null);

  return {
    fields,
    values: model.asReadonly(),

    isTyped: computed(() => Object.values(model()).some((value) => value !== '')),

    areBothTheSame: computed(() => {
      const { password, repeat } = model();

      return newPasswordMistake(password) === null && areSamePassword(password, repeat);
    }),

    codeMistake: computed(() => (refusedCode() === model().code ? WRONG_CODE[codeKind()] : null)),

    refuseCode: () => refusedCode.set(model().code),
  };
}
