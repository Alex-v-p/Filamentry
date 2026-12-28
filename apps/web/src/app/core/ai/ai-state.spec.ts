import { AiSettings, available } from './ai-state';

const READY: AiSettings = {
  accept_ai_tags: false,
  ai_on: true,
  answers_on: true,
  background_expiry_s: 86_400,
  descriptions_on: false,
  has_sample_ai: false,
  meaning_on: true,
  node: {
    checked_at: null,
    embedding_model: null,
    name: 'Test node',
    picture_model: null,
    state: 'ready',
    state_since: null,
    test: null,
    text_model: null,
  },
  parts: [{ part: 'answers', is_on: true, blocked_by: null }],
  queue_limit: 50,
  run_timeout_s: 60,
  sample_ai_on: false,
  tags_for_new_models: false,
  tags_on: true,
  version: 1,
};

describe('availability of new AI work', () => {
  it('only offers a feature with an enabled, unblocked part', () => {
    expect(available(undefined, 'answers')).toBe(false);
    expect(available(READY, 'answers')).toBe(true);
    expect(available(READY, 'meaning')).toBe(false);
    expect(available({ ...READY, ai_on: false }, 'answers')).toBe(false);
    expect(
      available(
        { ...READY, parts: [{ part: 'answers', is_on: false, blocked_by: null }] },
        'answers',
      ),
    ).toBe(false);
  });

  it.each(['unreachable', 'not_configured', 'refused', 'switched_off'] as const)(
    'leaves Ask out when the node is %s',
    (state) => {
      expect(available({ ...READY, node: { ...READY.node, state } }, 'answers')).toBe(false);
    },
  );

  it('leaves Ask out after the text step fails', () => {
    const parts = [{ part: 'answers', is_on: true, blocked_by: 'test_failed' }] as const;
    expect(available({ ...READY, parts: [...parts] }, 'answers')).toBe(false);
  });

  it('uses the sample AI when the server offers it and Written answers is available', () => {
    expect(available({ ...READY, sample_ai_on: true }, 'answers')).toBe(true);
    expect(available({ ...READY, ai_on: false, sample_ai_on: true }, 'answers')).toBe(false);
  });
});
