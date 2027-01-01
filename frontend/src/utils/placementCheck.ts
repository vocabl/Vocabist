/**
 * Optional 1-minute English placement check (pure, no network, zero dependencies).
 * Gives a rough starting CEFR estimate only — never claims formal certification.
 */
import type { OnboardingLevel } from '@/src/i18n/preferences';

export type PlacementQuestion = {
  id: string;
  level: 'A2' | 'B1' | 'B2' | 'C1';
  prompt: string;
  options: [string, string, string, string];
  answerIndex: 0 | 1 | 2 | 3;
};

export const PLACEMENT_QUESTIONS: readonly PlacementQuestion[] = [
  {
    id: 'p1',
    level: 'A2',
    prompt: 'Choose the best word: “I forgot my umbrella, so I got completely ___ in the rain.”',
    options: ['wet', 'tall', 'loud', 'early'],
    answerIndex: 0,
  },
  {
    id: 'p2',
    level: 'B1',
    prompt: 'What does “postpone” mean in “We had to postpone the trip until next month”?',
    options: ['Cancel permanently', 'Move to a later time', 'Pay in advance', 'Keep secret'],
    answerIndex: 1,
  },
  {
    id: 'p3',
    level: 'B2',
    prompt: 'Choose the best fit: “Even after two setbacks, she remained ___ and tried again.”',
    options: ['fragile', 'reluctant', 'resilient', 'ordinary'],
    answerIndex: 2,
  },
  {
    id: 'p4',
    level: 'B2',
    prompt: 'Choose the best fit: “New bus lanes should help ___ traffic during rush hour.”',
    options: ['imitate', 'alleviate', 'complicate', 'abandon'],
    answerIndex: 1,
  },
  {
    id: 'p5',
    level: 'C1',
    prompt: 'What does “pragmatic” mean in “They took a pragmatic approach to the tight budget”?',
    options: ['Practical and realistic', 'Careless and hurried', 'Purely theoretical', 'Easily offended'],
    answerIndex: 0,
  },
];

export const PLACEMENT_DISCLAIMER =
  'This is a quick starting suggestion based on 5 questions, not a formal CEFR certificate. You can pick any level below.';

export function scorePlacement(answers: Record<string, number>): {
  correct: number;
  total: number;
  suggestedLevel: OnboardingLevel;
} {
  let correct = 0;
  for (const q of PLACEMENT_QUESTIONS) {
    if (answers[q.id] === q.answerIndex) correct += 1;
  }
  const total = PLACEMENT_QUESTIONS.length;
  let suggestedLevel: OnboardingLevel = 'A1';
  if (correct <= 1) suggestedLevel = 'A2';
  else if (correct === 2) suggestedLevel = 'B1';
  else if (correct === 3 || correct === 4) suggestedLevel = 'B2';
  else suggestedLevel = 'C1';
  return { correct, total, suggestedLevel };
}
