import { Component, ElementRef, afterNextRender, inject, signal } from '@angular/core';

import { Button } from '../../shared/ui/button/button';
import {
  AnyEditForm,
  ChangedElsewhereNote,
  ConflictChoice,
  ConflictValues,
  RecordGone,
  TextField,
} from '../../shared/ui/forms';
import { ConflictDialog, ConflictDialogData } from '../../shared/ui/forms/form/conflict-dialog';
import { ConflictQuestion } from '../../shared/ui/forms/form/edit-form-types';
import { Icon } from '../../shared/ui/icon/icon';
import { PatternsBlock } from './forms-patterns-block';
import { SurfacePreview, previewOf, releaseFocus } from './surface-preview';

const CHANGED_AT = '2026-01-15T17:14:00Z';

const NAME_QUESTION: ConflictQuestion<never> = {
  changedAt: CHANGED_AT,
  conflicts: [
    {
      key: 'name',
      keys: ['name'],
      label: 'Name',
      noun: 'the name',
      plural: false,
      mine: 'Network cable sleeve',
      theirs: 'Wall sleeve for Ethernet',
      before: 'Split Ethernet sleeve',
    },
  ],
};

const HOURS_QUESTION: ConflictQuestion<never> = {
  changedAt: CHANGED_AT,
  conflicts: [
    {
      key: 'hours',
      keys: ['hours'],
      label: 'Hours',
      noun: 'the hours',
      plural: true,
      mine: 'Weekdays from 18:00',
      theirs: 'Weekdays from 17:30',
      before: 'Weekdays from 18:30',
    },
  ],
};

/** A form that stands still in the middle of a question. */
function frozenForm(question: ConflictQuestion<never>): AnyEditForm {
  return {
    fieldCount: 1,
    attempts: signal(1),
    mistakes: signal([]),
    saving: signal(false),
    slow: signal(false),
    noAnswer: signal(false),
    lateMistakes: signal(0),
    problem: signal(null),
    savedAt: signal(null),
    question: signal(question),
    changedElsewhere: signal(question),
    save: () => Promise.resolve('asking'),
    useMine: () => Promise.resolve('saved'),
    useOther: () => Promise.resolve('kept_other'),
    dismissQuestion: () => undefined,
    showChangedElsewhere: () => undefined,
    typedText: () => '',
    rememberField: () => undefined,
    focusLastField: () => undefined,
  };
}

/** Boards P18 and P10.12 to P10.14: the same thing changed on another device. */
@Component({
  selector: 'app-forms-patterns-conflicts',
  imports: [
    Button,
    ChangedElsewhereNote,
    ConflictChoice,
    ConflictValues,
    Icon,
    PatternsBlock,
    RecordGone,
    SurfacePreview,
    TextField,
  ],
  templateUrl: './forms-patterns-conflicts.html',
})
export class FormsPatternsConflicts {
  protected readonly nameForm = frozenForm(NAME_QUESTION);

  constructor() {
    const element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

    // The standing question takes the focus as a real one does.
    afterNextRender(() => releaseFocus(element));
  }

  protected readonly dialog = previewOf((surfaces) =>
    surfaces.open<ConflictDialog, ConflictDialogData>(ConflictDialog, {
      kind: 'dialog',
      title: 'These hours changed on another device',
      data: { what: 'The hours', form: frozenForm(HOURS_QUESTION) },
    }),
  );
}
