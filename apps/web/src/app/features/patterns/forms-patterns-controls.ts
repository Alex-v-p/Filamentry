import { Component } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Button } from '../../shared/ui/button/button';
import { Chip, SuggestedTag, Tag } from '../../shared/ui/button/chip';
import { SectionTabs } from '../../shared/ui/button/section-tabs';
import {
  CheckboxField,
  Choice,
  ErrorText,
  GramsField,
  RadioField,
  SearchField,
  SegmentedField,
  SelectField,
  StepperField,
  SwitchField,
  TextAreaField,
  TextField,
} from '../../shared/ui/forms';
import { PickOption } from '../../shared/ui/surface';
import { Icon } from '../../shared/ui/icon/icon';

/** Board P1: 20 controls in every state. */
@Component({
  selector: 'app-forms-patterns-controls',
  imports: [
    Button,
    CheckboxField,
    Chip,
    ErrorText,
    GramsField,
    Icon,
    RadioField,
    RouterLink,
    SearchField,
    SectionTabs,
    SegmentedField,
    SelectField,
    StepperField,
    SuggestedTag,
    SwitchField,
    Tag,
    TextAreaField,
    TextField,
  ],
  templateUrl: './forms-patterns-controls.html',
})
export class FormsPatternsControls {
  protected readonly states = [
    'Default',
    'Hover',
    'Focus',
    'Pressed',
    'Not available, with the reason',
    'Busy',
    'Error',
  ];

  protected readonly materials: PickOption<string>[] = [
    { value: 'petg', text: 'PETG' },
    { value: 'pla', text: 'PLA' },
    { value: 'abs', text: 'ABS' },
    { value: 'other', text: 'Other' },
    { value: 'unknown', text: 'Unknown' },
  ];

  protected readonly slots: PickOption<number>[] = [{ value: 1, text: 'Slot 1' }];

  protected readonly spools: Choice<string>[] = [
    { value: 'any', text: 'Any spool' },
    { value: 'black-a', text: 'Black A' },
  ];

  protected readonly blackA: Choice<string>[] = [{ value: 'black-a', text: 'Black A' }];

  protected readonly blackC: Choice<string>[] = [
    { value: 'black-c', text: 'Black C', unavailable: '176 g, too little' },
  ];

  protected readonly views: Choice<string>[] = [
    { value: 'day', text: 'Day' },
    { value: 'week', text: 'Week' },
  ];

  protected readonly tabs = [
    { id: 'files', text: 'Files' },
    { id: 'prints', text: 'Prints' },
  ];

  protected readonly notes = [
    {
      title: 'Hover and pressed',
      text: 'Hover uses the hover colour. Pressed uses the selected colour and moves 1 px down. Main and delete buttons go to 86 % on hover and 78 % when pressed. Touch screens show pressed only.',
    },
    {
      title: 'Focus',
      text: 'A 2.5 px ring, 2 px away, only for the keyboard. Inputs show it with the mouse too. It is never removed or covered.',
    },
    {
      title: 'Not available',
      text: 'The reason is always written next to the control, never only in a tooltip. Hide a control only when it can never apply.',
    },
    {
      title: 'Busy',
      text: 'The button keeps its place and never gets narrower. It says what it is doing and ignores more clicks. It keeps focus. Other buttons in the same form wait too.',
    },
  ];
}
