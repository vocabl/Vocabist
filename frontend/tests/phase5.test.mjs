// Phase 5: knowledge graph, learning paths, recommendations, scenarios, Home. Plain Node, no network.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { canAdd, connectionSummary, stateTone } from '../src/utils/graph.ts';
import {
  goalOptions, groupScenarios, homeRecommendation, pathActions, pathProgressLabel, stageStateLabel, timeLeftLabel,
} from '../src/utils/paths.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');
const item = (state) => ({ id: state, headword: state, state, state_label: state, reason: 'r' });

test('connections: state tones, who can be added, honest summary', () => {
  assert.equal(stateTone('mastered'), 'success');
  assert.equal(stateTone('struggling'), 'warning');
  assert.equal(stateTone('new'), 'neutral');
  assert.equal(canAdd('saved'), true);
  assert.equal(canAdd('learning'), false);
  const c = { groups: [{ items: [item('mastered'), item('learning'), item('new'), item('new')] }] };
  assert.equal(connectionSummary(c), '4 connected words: 1 you know well, 1 you are learning, 2 new to you.');
  assert.equal(connectionSummary({ groups: [] }), null);
});

test('paths: labels, final states and goal order', () => {
  assert.equal(pathProgressLabel({ stages_done: 2, stages_total: 6, progress: { percent: 40 } }), '2 of 6 stages · 40%');
  assert.equal(timeLeftLabel({ estimated_minutes_left: 25, estimated_days_left: 3 }), 'About 25 minutes left (3 days at your daily pace)');
  assert.equal(timeLeftLabel({ estimated_minutes_left: 0, estimated_days_left: 0 }), null);
  assert.deepEqual(pathActions('active').map((a) => a.status), ['paused', 'abandoned']);
  assert.deepEqual(pathActions('paused').map((a) => a.status), ['active', 'abandoned']);
  assert.deepEqual(pathActions('completed'), []);
  assert.deepEqual(pathActions('abandoned'), []);
  assert.equal(stageStateLabel('current'), 'Now');
  const g = goalOptions([{ goal: 'everyday', name: 'E' }, { goal: 'professional', name: 'P' }], ['professional']);
  assert.deepEqual(g.map((x) => [x.goal, x.yours]), [['professional', true], ['everyday', false]]);
});

test('scenarios grouped by goals; Home never repeats the reviews card', () => {
  const s = (id, yours) => ({ id, for_your_goals: yours });
  assert.deepEqual(groupScenarios([s('a', true), s('b', false)]).map((x) => x.title), ['For your goals', 'More situations']);
  assert.deepEqual(groupScenarios([s('b', false)]).map((x) => x.title), ['Situations']);
  assert.equal(homeRecommendation({ recommendation: { kind: 'review' } }), null);
  assert.equal(homeRecommendation({ recommendation: { kind: 'confusion', title: 't' } }).kind, 'confusion');
  assert.equal(homeRecommendation(null), null);
});

test('screens are wired to the server-authoritative endpoints', () => {
  const paths = src('app/paths/index.tsx');
  assert.match(paths, /const rid = requestId \?\? newRequestId\(\)/);            // retry reuses the same request id
  assert.match(src('app/paths/[id].tsx'), /\/paths\/\$\{id\}\/status/);
  assert.match(src('app/connections/[id].tsx'), /\/words\/\$\{id\}\/connections/);
  assert.match(src('app/connections/[id].tsx'), /\/paths\/\$\{activePath\}\/words/);
  assert.match(src('app/scenarios/[id].tsx'), /\/scenarios\/\$\{id\}\/check/);
  assert.match(src('app/read/[id].tsx'), /\/articles\/\$\{id\}\/words/);
  assert.match(src('app/read/index.tsx'), /'A1', 'A2', 'B1', 'B2', 'C1', 'C2'/);
  assert.match(src('app/(tabs)/home.tsx'), /api<HomeNext>\('\/home\/next'\)/);
  assert.match(src('app/(tabs)/practice.tsx'), /\/practice\/recommendations/);
  assert.match(src('app/session.tsx'), /testID="question-why"/);
  assert.match(src('app/word/[id].tsx'), /testID="explore-connections"/);
  assert.match(src('app/admin/scenarios.tsx'), /publishScenario\(s\.id, !!reviewed\[s\.id\]\)/);
});
