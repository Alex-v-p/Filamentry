import type { AiSettings } from '../../../core/ai/ai-state';
import type { components } from '../../../core/api/generated/api';
import { formatDateTime } from '../../../core/format/instant';

type Schemas = components['schemas'];

export type SettingsUpdate = Schemas['AiSettingsUpdate'];
type DetectionBlock = Schemas['DetectionBlock'];
type AiBlock = Schemas['AiBlock'];

export const PART_SWITCHES = [
  { key: 'answers_on', part: 'answers', label: 'Written answers' },
  { key: 'tags_on', part: 'tags', label: 'Suggested tags' },
  { key: 'descriptions_on', part: 'descriptions', label: 'Model summaries' },
  { key: 'meaning_on', part: 'meaning', label: 'Search by meaning' },
] as const;

export type SettingSwitch =
  | (typeof PART_SWITCHES)[number]['key']
  | 'ai_on'
  | 'tags_for_new_models'
  | 'accept_ai_tags'
  | 'sample_ai_on';

export function switchValue(settings: AiSettings, key: SettingSwitch): boolean {
  return key === 'ai_on' ? (settings.ai_saved_on ?? settings.ai_on) : settings[key];
}

export function settingsUpdate(settings: AiSettings): SettingsUpdate {
  return {
    version: settings.version,
    ai_on: switchValue(settings, 'ai_on'),
    answers_on: settings.answers_on,
    tags_on: settings.tags_on,
    descriptions_on: settings.descriptions_on,
    meaning_on: settings.meaning_on,
    tags_for_new_models: settings.tags_for_new_models,
    accept_ai_tags: settings.accept_ai_tags,
    sample_ai_on: settings.sample_ai_on,
    queue_limit: settings.queue_limit,
    run_timeout_s: settings.run_timeout_s,
    background_expiry_s: settings.background_expiry_s,
  };
}

export const BLOCK_WORDS: Record<AiBlock | DetectionBlock, string> = {
  ai_off: 'Needs AI',
  not_set_up: 'Not set up',
  no_answer: 'The AI server doesn’t answer',
  not_allowed: 'This address isn’t allowed, it must be in your own network',
  test_failed: 'The last connection test failed. Test the connection again.',
  no_picture_model: 'No picture model is set up',
  sample_only: 'The sample AI only checks the recorded print.',
  trial_needed: 'Try camera detection before turning it on.',
  no_camera: 'Needs a camera',
  no_printer: 'Needs a printer',
};

export function nodeState(settings: AiSettings, stale: boolean): string {
  if (settings.has_sample_ai) {
    return settings.ai_on && settings.sample_ai_on ? 'On' : 'Off';
  }

  if (settings.node.state === 'not_configured') {
    return 'Not set up';
  }

  if (!settings.ai_on) {
    return 'Off';
  }

  if (stale) {
    return 'Connection status unknown';
  }

  switch (settings.node.state) {
    case 'ready':
      return 'Answering';
    case 'unknown':
      return 'Not checked yet';
    case 'unreachable': {
      const since = formatDateTime(settings.node.state_since);

      return since ? `Doesn’t answer since ${since}` : 'Doesn’t answer';
    }
    case 'refused':
      return BLOCK_WORDS.not_allowed;
    case 'switched_off':
      return 'Off';
  }
}

export const STEP_LABELS: Record<Schemas['ConnectionStep'], string> = {
  address: 'Connection',
  text: 'Text',
  pictures: 'Pictures',
  meaning: 'Meaning',
};

export const STEP_OUTCOMES: Record<Schemas['StepOutcome'], string> = {
  passed: 'Passed',
  failed: 'Failed',
  not_set_up: 'Not set up',
  not_run: 'Not checked',
};

/** Only known codes are displayed. Provider diagnostics can contain the address. */
export function providerReason(code: string | null): string | null {
  switch (code) {
    case 'ai_endpoint_refused':
      return BLOCK_WORDS.not_allowed;
    case 'ai_unreachable':
      return BLOCK_WORDS.no_answer;
    case 'ai_not_configured':
      return BLOCK_WORDS.not_set_up;
    case 'ai_timed_out':
      return 'The AI server took too long to answer.';
    case 'ai_invalid_reply':
      return 'The AI reply couldn’t be used.';
    case 'ai_model_missing':
      return 'The model isn’t available on the AI server.';
    default:
      return null;
  }
}

export function testBlock(settings: AiSettings, step: Schemas['ConnectionStep']): string {
  const failed = settings.node.test?.steps.find(
    (result) => result.step === step && result.outcome === 'failed',
  );
  const reason = providerReason(failed?.reason ?? null);

  return reason ? `${reason} Test the connection again.` : BLOCK_WORDS.test_failed;
}
