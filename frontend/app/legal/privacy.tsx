import React from 'react';
import { LegalPage } from '@/src/components/LegalPage';
import { legal } from '@/src/legal';

// Describes only what this version of the app actually does (see docs/PRIVACY_FACTS.md).
export default function Privacy() {
  return (
    <LegalPage
      kind="privacy"
      title="Privacy policy"
      webUrl={legal.privacyUrl}
      intro="This page explains what Vocabist stores about you, why, and how you can delete it."
      sections={[
        {
          title: 'What we store',
          body: [
            'Account: your email address, the name you choose, and a securely hashed password. If you sign in with Google we store the email, name and profile picture Google shares; we do not receive your Google password.',
            'Profile photo, if you add one: it is cropped to a square and made smaller on your phone, then stored with your account in our database. Only you see it in the app. Removing it in Settings, or deleting your account, deletes it.',
            'Learning: your answers to practice questions, which words you have practised, saved words, your daily goal, level and learning reason, practice sessions (including an unfinished session, so you can continue on another device), learning paths you create, and your progress and review schedule.',
            'Preferences: your country, app and explanation languages, English variety, time zone and display choices.',
            'Usage events: actions such as starting a session or viewing a word, used to show your progress and to improve the app.',
            'On this device only: your sign-in token (in the device’s secure storage), translation language, pronunciation accent, recent searches and an unfinished practice session.',
          ],
        },
        {
          title: 'Text and photos you send for help',
          body: [
            'Sentences you write, text you translate, and photos or documents you scan are sent to our server and processed by AI language services from NVIDIA to give feedback, translations or word lists. We keep a record that you wrote a sentence, not the sentence itself. Photos and documents you scan are processed and not stored. Translations are kept for up to 7 days in the server’s memory to avoid repeating work; they are not linked to your account.',
            'Speaking practice: when pronunciation feedback is available, a recording is made only while you tap Record (at most 30 seconds). It is sent to our server and to Microsoft Azure AI Speech to compare it with the text you read. It stays on your phone only so you can play it back, until you record again or leave the screen. Neither we nor the speech service store the recording. We keep the scores and which word or text you practised, not the recording or what was heard. You need to allow microphone access the first time; you can turn it off in your phone settings at any time.',
            'Words you import from text or photos may be added to the shared word library for review. They are not linked to your name.',
            'AI feedback can be wrong. It is guidance, not a grade.',
          ],
        },
        {
          title: 'How it is used',
          body: [
            'To run your account, choose words and reviews for you, and show your progress. We do not sell your data and do not use it for advertising.',
          ],
        },
        {
          title: 'Where it is stored',
          body: [
            'Account and learning data are stored in a Supabase database. Data is sent over encrypted connections (HTTPS).',
          ],
        },
        {
          title: 'Deleting your data',
          body: [
            'You can delete your account in Profile → Account → Delete account. This permanently removes your account, profile, preferences, progress, answers, saved words, practice sessions, learning paths, sign-in sessions and usage events from our database, and removes your account from the AI usage log.',
            'Not removed by this: records of changes to Pro access and notifications from a payment provider, if any exist for your account. If database backups exist, copies in them are not removed immediately.',
          ],
        },
        ...(legal.minimumAge
          ? [{ title: 'Age', body: [`Vocabist is for people aged ${legal.minimumAge} and over.`] }]
          : []),
      ]}
    />
  );
}
