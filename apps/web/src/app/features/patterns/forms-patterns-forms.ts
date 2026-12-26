import { Component, Directive, signal } from '@angular/core';
import { of, throwError } from 'rxjs';

import { ApiProblem } from '../../core/api/problem';
import {
  changedOnce,
  keepsChanging,
  lookedUpRefusal,
  neverArrived,
} from '../../core/saves/save-rules';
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

const DISK_FULL = new ApiProblem({
  kind: 'problem',
  status: 507,
  code: 'disk_full',
  detail: 'The server’s disk is full.',
});

const CHANGED_ELSEWHERE = new ApiProblem({
  kind: 'problem',
  status: 409,
  code: 'changed_elsewhere',
  detail: 'Reload and try again.',
});

/** Fields as they are while their form is being saved. */
@Directive({
  selector: '[appPatternsSaving]',
  providers: [{ provide: FORM_CHECKS, useValue: { attempts: signal(0), locked: signal(true) } }],
})
export class PatternsSaving {}

/** Board P7: a form from empty to saved, refused, without an answer and leaving. */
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

  protected readonly refused = { problem: signal(DISK_FULL), noAnswer: signal(false) };

  protected readonly noAnswer = { problem: signal(null), noAnswer: signal(true) };

  protected readonly neverArrived = { problem: signal(neverArrived()), noAnswer: signal(false) };

  protected readonly withoutFile = {
    ...this.neverArrived,
    fillInAgain: signal('Choose the file again'),
  };

  protected readonly unknownReason = {
    problem: signal(lookedUpRefusal(null)),
    noAnswer: signal(false),
  };

  protected readonly keepsChanging = {
    problem: signal(keepsChanging(CHANGED_ELSEWHERE)),
    noAnswer: signal(false),
  };

  protected readonly changedOnce = {
    problem: signal(changedOnce(CHANGED_ELSEWHERE)),
    noAnswer: signal(false),
  };

  protected readonly saved = {
    slow: signal(false),
    savedAt: signal('2026-01-15T17:16:00Z'),
  };

  protected readonly slow = { slow: signal(true), savedAt: signal(null) };

  protected readonly suggestTags = createImmediateSave<boolean>({
    id: 'patterns-suggest-tags',
    name: 'Suggest tags',
    current: () => true,
    send: () => of(null),
  });

  protected readonly suggestDescriptions = createImmediateSave<boolean>({
    id: 'patterns-suggest-descriptions',
    name: 'Suggest descriptions',
    current: () => false,
    send: () => throwError(() => DISK_FULL),
  });

  protected readonly diskFull = DISK_FULL;
}
