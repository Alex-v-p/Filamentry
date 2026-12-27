import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { FORM_SURFACES } from '../../../shared/ui/forms';
import { Surfaces } from '../../../shared/ui/surface';
import { cleanUpPage } from '../../../shared/ui/surface/surface-testing';
import { answer, button, setUpOrganise } from '../../library/select/organise-testing';
import { SpoolChoiceDialog } from './spool-choice-dialog';

describe('SpoolChoiceDialog', () => {
  let http: HttpTestingController;

  beforeEach(async () => {
    sessionStorage.clear();
    TestBed.configureTestingModule({
      providers: [{ provide: FORM_SURFACES, useExisting: Surfaces }],
    });
    http = await setUpOrganise();
  });

  afterEach(cleanUpPage);

  it('says the server’s reason for two colours, without "Try again"', async () => {
    TestBed.inject(Surfaces).open(SpoolChoiceDialog, {
      kind: 'dialog',
      title: 'Choose another spool',
      data: { runIds: ['run-1', 'run-2'] },
    });
    await answer(
      http,
      '/api/v1/planner/plates/run-1/spools',
      {
        code: 'several_colours',
        detail: 'These plates don’t have one colour together.',
        status: 409,
      },
      409,
    );

    expect(document.body.textContent).toContain('don’t have one colour together');
    expect(() => button('Try again')).toThrow();
  });
});
