import { Component, ElementRef, inject, viewChild } from '@angular/core';

import { Connection } from '../../core/shell/connection';
import { QuickUploads } from '../../core/uploads/quick-uploads';
import { SubmitFeedback, SubmitFeedbackDirective, SubmitSummary } from '../ui/forms';

@Component({
  selector: 'app-add-files-button',
  imports: [SubmitFeedbackDirective, SubmitSummary],
  template: `
    <div [appSubmitFeedback]="feedback">
      <input #picker type="file" multiple hidden (change)="chosen(picker)" />
      <button type="button" class="btn pri min-h-11" (click)="feedback.submit()">Add files</button>
      <app-submit-summary [feedback]="feedback" />
    </div>
  `,
})
export class AddFilesButton {
  private readonly connection = inject(Connection);
  private readonly uploads = inject(QuickUploads);
  private readonly picker = viewChild.required<ElementRef<HTMLInputElement>>('picker');

  protected readonly feedback = new SubmitFeedback({
    validate: () =>
      this.connection.isOffline() ? [{ message: 'Connect to Filamentry to add files.' }] : [],
    submit: () => this.picker().nativeElement.click(),
  });

  protected chosen(picker: HTMLInputElement): void {
    this.uploads.queue.add(Array.from(picker.files ?? []));
    picker.value = '';
  }
}
