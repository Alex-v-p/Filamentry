import { Component, Directive, signal } from '@angular/core';
import { of, throwError } from 'rxjs';

import { ApiProblem } from '../../core/api/problem';
import { Button } from '../../shared/ui/button/button';
import {
  GramsField,
  SaveProblem,
  SaveStatusText,
  SwitchField,
  TextField,
  createImmediateSave,
} from '../../shared/ui/forms';
import { FORM_CHECKS } from '../../shared/ui/forms/fields/field-base';
import { FormMistake } from '../../shared/ui/forms/form/edit-form-types';
import { MistakeList } from '../../shared/ui/forms/form/form-messages';
import { Icon } from '../../shared/ui/icon/icon';
import { PatternsBlock } from './forms-patterns-block';

const NO_ANSWER = new ApiProblem({
  kind: 'unreachable',
  status: 0,
  code: 'unreachable',
  detail: '',
});

/** Fields as they are while their form is being saved. */
@Directive({
  selector: '[appPatternsSaving]',
  providers: [{ provide: FORM_CHECKS, useValue: { attempts: signal(0), locked: signal(true) } }],
})
export class PatternsSaving {}

/** Board P7: a form from empty to saved, failed and leaving. */
@Component({
  selector: 'app-forms-patterns-forms',
  imports: [
    Button,
    GramsField,
    Icon,
    MistakeList,
    PatternsBlock,
    PatternsSaving,
    SaveProblem,
    SaveStatusText,
    SwitchField,
    TextField,
  ],
  templateUrl: './forms-patterns-forms.html',
})
export class FormsPatternsForms {
  protected readonly mistakes: FormMistake[] = [
    'Name: another spool is called Black A',
    'Weight on the scale: less than the empty spool',
  ].map((text) => ({ text, element: null, focus: () => undefined }));

  protected readonly failed = { problem: signal(NO_ANSWER) };

  protected readonly saved = {
    slow: signal(false),
    savedAt: signal('2026-01-15T17:16:00Z'),
  };

  protected readonly slow = { slow: signal(true), savedAt: signal(null) };

  protected readonly suggestTags = createImmediateSave<boolean>({
    current: () => true,
    send: () => of(null),
  });

  protected readonly suggestDescriptions = createImmediateSave<boolean>({
    current: () => false,
    send: () => throwError(() => NO_ANSWER),
  });
}
