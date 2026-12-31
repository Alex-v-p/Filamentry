import { HttpTestingController } from '@angular/common/http/testing';
import { signal } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';

import { Viewport } from '../../../core/shell/viewport';
import { QuickUploads } from '../../../core/uploads/quick-uploads';
import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { answer, setUpOrganise } from '../../library/select/organise-testing';
import { AddPage } from './add-page';

const FILES = '/api/v1/imports/files';

const row = (id: string, name: string, status: string) => ({
  id,
  version: 1,
  status,
  question: null,
  file_name: name,
  goes_with: [],
  size_bytes: 1,
  found: null,
  model_id: null,
  reason_code: null,
  created_at: '2026-01-15T10:00:00Z',
});

describe('AddPage', () => {
  let http: HttpTestingController;
  let fixture: ComponentFixture<AddPage>;
  const isPhone = signal(true);

  beforeEach(async () => {
    sessionStorage.clear();
    isPhone.set(true);
    http = await setUpOrganise([{ provide: Viewport, useValue: { isPhone } }]);
    vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);
    fixture = TestBed.createComponent(AddPage);
    document.querySelector('main')!.append(fixture.nativeElement);
  });

  afterEach(cleanUpPage);

  it('keeps sending when the person leaves the page', async () => {
    const list = { items: [], total: 0, waiting: 0, checker_seen_at: null };
    await answer(http, FILES, list);

    const uploads = TestBed.inject(QuickUploads);
    const drop = uploads.add([new File(['test'], 'clip.txt')]);
    const upload = http.expectOne('/api/v1/imports/uploads/files');
    const item = upload.request.body.get('item_id');

    fixture.destroy();
    expect(upload.cancelled).toBe(false);
    upload.flush(
      { id: 'receipt', stored: true, entry_id: 'clip' },
      { status: 201, statusText: 'Created' },
    );
    await settle();

    const finish = http.expectOne(`/api/v1/imports/drops/${drop}/finish`);
    expect(finish.request.body.item_ids).toEqual([item]);
    finish.flush({ saved: 1, refused: 0, pending: 0, review: 0, finished: true, undone: false });
    await settle();

    expect(uploads.queue.items()[0].result?.stored).toBe(true);
  });

  it('reuses the original device and request key after resizing during a lost response', async () => {
    await answer(http, FILES, { items: [], total: 0, waiting: 0, checker_seen_at: null });

    const uploads = TestBed.inject(QuickUploads);
    uploads.add([new File(['test'], 'clip.txt')]);
    const first = http.expectOne('/api/v1/imports/uploads/files');
    expect(first.request.body.get('device')).toBe('phone');
    first.error(new ProgressEvent('error'));

    isPhone.set(false);
    uploads.retry(uploads.queue.items()[0]);
    const retry = http.expectOne('/api/v1/imports/uploads/files');
    expect(retry.request.body.get('device')).toBe('phone');
    expect(retry.request.body.get('item_id')).toBe(first.request.body.get('item_id'));
    expect(retry.request.headers.get('Idempotency-Key')).toBe(
      first.request.headers.get('Idempotency-Key'),
    );
    retry.flush({ id: 'one', stored: true, entry_id: 'clip' });
    await settle();
    http.expectOne((request) => request.url.endsWith('/finish')).flush({ saved: 1 });
  });

  it('records a proxy 413 without resending the file and allows Undo for the rest', async () => {
    await answer(http, FILES, { items: [], total: 0, waiting: 0, checker_seen_at: null });

    const uploads = TestBed.inject(QuickUploads);
    const drop = uploads.add([new File(['test'], 'large.3mf'), new File(['ok'], 'small.txt')]);
    const original = http.expectOne('/api/v1/imports/uploads/files');
    original.flush(null, { status: 413, statusText: 'Payload Too Large' });

    const refused = http.expectOne('/api/v1/imports/uploads/files');
    expect(refused.request.body.get('item_id')).toBe(original.request.body.get('item_id'));
    expect(refused.request.body.get('proxy_refused_bytes')).toBe('4');
    expect(refused.request.body.get('file').size).toBe(0);
    refused.flush({ id: 'large', stored: false, reason: 'This file is over the size limit.' });

    const small = http.expectOne('/api/v1/imports/uploads/files');
    small.flush({ id: 'small', stored: true, entry_id: 'small-model' });
    await settle();

    const url = `/api/v1/imports/drops/${drop}`;
    const finish = http.expectOne(`${url}/finish`);
    expect(finish.request.body.item_ids).toEqual([
      original.request.body.get('item_id'),
      small.request.body.get('item_id'),
    ]);
    finish.flush({ saved: 1, refused: 1, basis: 'saved', undo: { kind: 'batch', id: drop } });
    await settle();

    const host: HTMLElement = fixture.nativeElement;
    expect(host.textContent).toContain('large.3mf · This file is over the size limit.');
    const undo = Array.from(host.querySelectorAll('button')).find(
      (button) => button.textContent?.trim() === 'Undo',
    );
    expect(undo).toBeDefined();
    undo!.click();
    http.expectOne(`${url}/undo`).flush({ saved: 1, refused: 1, undone: true });
    await settle();
  });

  it('says which file a joined upload goes with, and never discards it', async () => {
    const list = { items: [], total: 0, waiting: 0, checker_seen_at: null };
    const main = {
      ...row('main', 'knob.stl', 'ready'),
      goes_with: [{ id: 'gcode', file_name: 'knob.gcode', size_bytes: 1, status: 'ready' }],
    };

    await answer(http, FILES, list);
    fixture.componentInstance.queue.add([new File(['G1'], 'knob.gcode')]);
    await answer(http, '/api/v1/imports/uploads/files', row('gcode', 'knob.gcode', 'checking'));

    void fixture.componentInstance['followUploads']();
    await answer(http, FILES, list);
    await answer(http, `${FILES}/gcode`, main);

    expect(fixture.nativeElement.textContent).toContain('Goes with knob.stl');

    fixture.componentInstance['remove'](fixture.componentInstance.queue.items()[0].id);
    await settle();

    http.expectNone(`${FILES}/discard`);
  });

  it('puts the file with the plate that the planner asked it for', async () => {
    const list = { items: [], total: 0, waiting: 0, checker_seen_at: null };

    fixture.componentRef.setInput('plate', 'plate-1');
    fixture.componentRef.setInput('model', 'model-1');
    await answer(http, FILES, list);

    expect(fixture.nativeElement.textContent).toContain('for the plate you came from');

    fixture.componentInstance.queue.add([new File(['G1'], 'rails.gcode')]);
    await answer(http, '/api/v1/imports/uploads/files', {
      ...row('gcode', 'rails.gcode', 'question'),
      found: { plates: 1 },
    });

    const draft = http.expectOne(`${FILES}/gcode/draft`);

    expect(draft.request.body.changes.belongs_to).toEqual({
      kind: 'plate',
      model_id: 'model-1',
      plate_id: 'plate-1',
      contents: [],
    });
    draft.flush({});
    await settle();

    expect(TestBed.inject(Router).navigateByUrl).toHaveBeenCalledWith('/add/gcode');
  });
});
