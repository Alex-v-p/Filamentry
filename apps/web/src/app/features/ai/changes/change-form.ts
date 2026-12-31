import {
  Component,
  DestroyRef,
  Injector,
  computed,
  effect,
  inject,
  input,
  output,
  runInInjectionContext,
  signal,
  untracked,
} from '@angular/core';
import { FormField, validate } from '@angular/forms/signals';
import { Router } from '@angular/router';
import { catchError, map, of, switchMap, throwError } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { ApiProblem } from '../../../core/api/problem';
import { Button } from '../../../shared/ui/button/button';
import {
  CheckboxField,
  EditForm,
  EditFormDirective,
  SaveProblem,
  SubmitFieldDirective,
  SubmitSummary,
  TextField,
  createEditForm,
  nameRule,
} from '../../../shared/ui/forms';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { UnsavedChanges } from '../../../shared/ui/surface';
import { ChangeActions, LibraryChange } from './change-actions';

interface ChangeValues {
  name: string;
  modelIds: string[];
  collectionId: string | null;
}

@Component({
  selector: 'app-change-form',
  imports: [
    Button,
    CheckboxField,
    DemoMark,
    EditFormDirective,
    FormField,
    SaveProblem,
    SubmitFieldDirective,
    SubmitSummary,
    TextField,
  ],
  templateUrl: './change-form.html',
})
export class ChangeForm {
  readonly initial = input.required<LibraryChange>();

  // Refreshes can update a decision while the original form still holds a draft.
  readonly latest = input<LibraryChange | null>(null);
  readonly updatedChange = output<LibraryChange>();

  private readonly api = inject(ApiClient);
  private readonly actions = inject(ChangeActions);
  private readonly router = inject(Router);
  private readonly unsaved = inject(UnsavedChanges);
  private readonly destroyRef = inject(DestroyRef);

  protected readonly updated = signal<LibraryChange | null>(null);
  protected readonly change = computed(() => this.updated() ?? this.latest() ?? this.initial());
  protected readonly expanded = signal(false);
  protected readonly turningDown = signal(false);

  private readonly editor = signal<EditForm<ChangeValues, LibraryChange> | null>(null);
  private readonly waitingForDecision = signal(false);
  private readonly attemptedName = signal<string | null>(null);
  private closePanel: (() => Promise<void>) | undefined;

  readonly saving = computed(() => !!this.editor()?.saving() || this.turningDown());
  readonly noAnswer = computed(() => !!this.editor()?.noAnswer() || this.waitingForDecision());

  constructor() {
    // The form starts with the panel's record. Keep it alive while the same change is refreshed.
    effect(() => {
      const initial = this.initial();

      if (!untracked(this.editor)) {
        // Input values are ready during this effect. The injector belongs to this component.
        untracked(() => this.start(initial));
      }
    });
  }

  private readonly injector = inject(Injector);

  private start(initial: LibraryChange): void {
    this.editor.set(runInInjectionContext(this.injector, () => this.createForm(initial)));
    this.closePanel = this.actions.open(initial.id);
  }

  /** Called on a deliberate close. Destroying the view or tab doesn't report a close. */
  end(): void {
    if (!this.saving() && !this.noAnswer()) {
      this.reportPanelClose();
    }
  }

  protected readonly form = this.editor.asReadonly();
  protected readonly decisionPending = this.waitingForDecision.asReadonly();
  protected readonly creating = computed(() => {
    return this.change().sort === 'new_collection' && !this.editor()?.values().collectionId;
  });
  protected readonly takingOut = computed(() => {
    const { items } = this.change();
    return items.some((item) => item.is_removed);
  });
  protected readonly chosen = computed(() => new Set(this.editor()?.values().modelIds ?? []));
  protected readonly models = computed(() => {
    const { items } = this.change();
    return this.expanded() ? items : items.slice(0, 20);
  });
  protected readonly name = computed(() => {
    return this.editor()?.values().name || this.change().collection?.name || 'The change';
  });
  protected readonly decision = computed(() => {
    switch (this.change().state) {
      case 'ended':
        return this.change().decided_at === this.change().ends_at
          ? 'Ended, not decided within 24 h'
          : 'Ended';
      case 'turned_down':
        return 'Already turned down on another device';
      case 'accepted':
        return 'Accepted';
      case 'undone':
        return 'Undone';
      default:
        return null;
    }
  });
  protected readonly sameName = computed(() => {
    const current = this.editor()?.values().name.trim();
    const problem = this.editor()?.problem();
    const id = problem?.context['id'];
    const name = problem?.context['name'];

    if (problem?.code === 'name_taken' && typeof id === 'string' && typeof name === 'string') {
      return current === this.attemptedName() ? { id, name } : null;
    }

    const same = this.change().same_name;

    return same && current?.toLowerCase() === same.name.toLowerCase() ? same : null;
  });

  protected keepEditingName(event: Event): void {
    // The approval button is the only control that submits this change.
    if (event instanceof KeyboardEvent && !event.isComposing) {
      event.preventDefault();
    }
  }

  protected toggle(id: string, checked: boolean): void {
    const value = this.editor()?.fields.modelIds().value;
    const ids = this.change().items.map((item) => item.model_id);

    value?.update((before) => ids.filter((one) => (one === id ? checked : before.includes(one))));
  }

  protected useExisting(existing: { id: string; name: string }): void {
    const form = this.editor();

    if (form && !this.saving() && !this.noAnswer()) {
      form.fields.collectionId().value.set(existing.id);
      form.fields.name().value.set(existing.name);
    }
  }

  protected async turnDown(): Promise<void> {
    if (this.saving() || this.noAnswer() || this.decision()) {
      return;
    }

    if (!(await this.unsaved.confirmLeaving())) {
      return;
    }

    const change = this.change();
    const answerAddress = this.router.url;
    this.turningDown.set(true);
    const first = await this.actions.turnDown(
      change,
      () => {
        this.turningDown.set(false);
        this.waitingForDecision.set(false);
        this.reportPanelClose();
        if (!this.destroyRef.destroyed && this.router.url === answerAddress) {
          this.actions.dismiss();
        }
      },
      () => {
        this.turningDown.set(false);
        this.waitingForDecision.set(false);
        this.actions.read(change.id).subscribe({
          next: (latest) => {
            this.updated.set(latest);
            this.updatedChange.emit(latest);
          },
          error: () => undefined,
        });
      },
    );

    if (first === 'no_answer') {
      this.turningDown.set(false);
      this.waitingForDecision.set(true);
    }
  }

  private createForm(initial: LibraryChange): EditForm<ChangeValues, LibraryChange> {
    const { id } = initial;
    const address = this.router.url;
    const saved = (change: LibraryChange, stillOpen: boolean) => {
      if (change.state !== 'accepted') {
        return;
      }

      const restored = !this.attemptedName() && !this.editor()?.values().collectionId;
      const creates = this.creatingRequest || (initial.sort === 'new_collection' && restored);

      if (stillOpen) {
        this.reportPanelClose();
      }

      this.actions.accepted(change, creates, stillOpen);
    };

    return createEditForm<ChangeValues, LibraryChange>({
      id: `ai-change-${id}`,
      subject: 'the proposed change',
      record: {
        values: {
          name: initial.collection?.name ?? initial.name ?? '',
          modelIds: initial.items.map((item) => item.model_id),
          collectionId: initial.collection?.id ?? null,
        },
        version: null,
      },
      fields: {
        name: { label: 'Name', noun: 'the name' },
        modelIds: {
          label: 'Models',
          noun: 'the checked models',
          plural: true,
          show: (ids) =>
            this.change()
              .items.filter((item) => ids.includes(item.model_id))
              .map((item) => item.name)
              .join(', '),
        },
        collectionId: { label: 'Collection', noun: 'the collection', show: () => this.name() },
      },
      rules: (path) => {
        if (initial.sort === 'new_collection') {
          nameRule(path.name, 'Type a name.', 100);
        }

        validate(path.modelIds, ({ value }) => {
          return value().length ? null : { kind: 'empty', message: 'Select at least one model.' };
        });
      },
      send: ({ values, idempotencyKey }) => {
        this.attemptedName.set(values.name);
        this.creatingRequest = initial.sort === 'new_collection' && values.collectionId === null;

        return this.api
          .post('/api/v1/ai/changes/{change_id}/accept', {
            path: { change_id: id },
            idempotencyKey,
            body: {
              model_ids: values.modelIds,
              name: this.creatingRequest ? values.name : null,
              collection_id: values.collectionId,
            },
          })
          .pipe(catchError((error: unknown) => this.refreshRefused(id, error)));
      },
      readStored: () => this.actions.read(id),
      whenClosed: {
        about: 'Proposed change',
        name: (values) => `“${values.name}”`,
        address,
        reopen: () => void this.router.navigateByUrl(address),
        saved: (change) => saved(change, false),
      },
      onSaved: (change) => saved(change, true),
    });
  }

  private creatingRequest = false;

  private reportPanelClose(): void {
    void this.closePanel?.();
    this.closePanel = undefined;
  }

  private refreshRefused(id: string, error: unknown) {
    const refused = ApiProblem.from(error);
    const detail = refused.detail.replace(/\bproposal\b/gi, 'change');
    const problem = detail === refused.detail ? refused : new ApiProblem({ ...refused, detail });
    const needsRefresh = [
      'change_list_changed',
      'change_ended',
      'change_turned_down',
      'change_accepted',
    ];

    if (!needsRefresh.includes(problem.code)) {
      return throwError(() => problem);
    }

    return this.actions.read(id).pipe(
      map((latest) => {
        this.updated.set(latest);
        this.updatedChange.emit(latest);
        const chosen = this.chosen();

        if (problem.code === 'change_list_changed') {
          const stillAvailable = latest.items.filter((item) => chosen.has(item.model_id));
          this.editor()
            ?.fields.modelIds()
            .value.set(stillAvailable.map((item) => item.model_id));
        }
      }),
      catchError(() => of(undefined)),
      switchMap(() => throwError(() => problem)),
    );
  }
}
