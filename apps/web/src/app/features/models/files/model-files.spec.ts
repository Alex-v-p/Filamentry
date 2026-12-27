import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { describe, expect, it, vi } from 'vitest';

import { Surfaces } from '../../../shared/ui/surface';
import { ModelFiles } from './model-files';

function dropOf(...names: string[]): Event {
  const event = new Event('drop', { bubbles: true, cancelable: true });
  const files = names.map((name) => new File(['x'], name));

  Object.defineProperty(event, 'dataTransfer', { value: { files, types: ['Files'] } });

  return event;
}

describe('dropping files on the page of a model', () => {
  it('opens a revision for files to print, and Add files for a mix', () => {
    const open = vi.fn();

    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: Surfaces, useValue: { open } },
      ],
    });

    const fixture = TestBed.createComponent(ModelFiles);

    fixture.componentRef.setInput('modelId', 'm1');
    fixture.componentRef.setInput('revisionId', null);
    fixture.detectChanges();
    TestBed.inject(HttpTestingController);

    document.body.dispatchEvent(dropOf('rail.stl', 'rail.3mf'));
    document.body.dispatchEvent(dropOf('rail.stl', 'photo.jpg'));

    const purposes = open.mock.calls.map(([, options]) => options.data.purpose);

    expect(purposes).toEqual(['revision', 'files']);
  });
});
