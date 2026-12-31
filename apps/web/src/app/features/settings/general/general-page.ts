import { Component } from '@angular/core';

import { DemoSection } from '../demo/demo-section';
import { SettingsFrame } from '../settings-frame';
import { AiSection } from './ai-section';
import { AlertsSection } from './alerts-section';
import { AppearanceSection } from './appearance-section';
import { FoldersSection } from './folders-section';
import { PasswordSection } from './password-section';

/** Folders, alerts, AI, appearance, password and demo data (boards F22 and F31). */
@Component({
  selector: 'app-general-settings-page',
  imports: [
    AiSection,
    AlertsSection,
    AppearanceSection,
    DemoSection,
    FoldersSection,
    PasswordSection,
    SettingsFrame,
  ],
  template: `
    <app-settings-frame phoneTitle="Settings" first="folders">
      <app-folders-section />

      <app-alerts-section />

      <app-ai-section />

      <app-appearance-section />

      <app-password-section />

      <app-demo-section />
    </app-settings-frame>
  `,
})
export class GeneralPage {}
