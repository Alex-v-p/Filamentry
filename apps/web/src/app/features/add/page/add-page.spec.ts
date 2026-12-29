import { HttpTestingController } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';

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

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise();
    vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);
    fixture = TestBed.createComponent(AddPage);
    document.querySelector('main')!.append(fixture.nativeElement);
  });

  afterEach(cleanUpPage);

  it('keeps sending when the person leaves the page', async () => {
    const list = { items: [], total: 0, waiting: 0, checker_seen_at: null };
    await answer(http, FILES, list);

    const queue = TestBed.inject(QuickUploads).queue;
    const drop = queue.add([new File(['test'], 'clip.txt')]);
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

    expect(queue.items()[0].result?.stored).toBe(true);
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
