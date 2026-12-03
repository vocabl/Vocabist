import React from 'react';
import { LegalPage } from '@/src/components/LegalPage';
import { legal } from '@/src/legal';

export default function Terms() {
  return (
    <LegalPage
      title="Terms of service"
      webUrl={legal.termsUrl}
      intro="These terms describe how Vocabist may be used. They are a draft until the operator reviews them."
      sections={[
        {
          title: 'The service',
          body: [
            'Vocabist helps you learn English vocabulary with word pages, practice, reviews and progress tracking.',
            'Vocabist is a learning tool. Progress by CEFR level reflects the words you practise, not an official language qualification.',
          ],
        },
        {
          title: 'Your account',
          body: [
            'Keep your password private. You are responsible for activity on your account. You can delete your account at any time from Profile.',
          ],
        },
        {
          title: 'AI-generated content',
          body: [
            'Some explanations, translations and sentence feedback are produced by AI language services and may contain mistakes. Check important information with a teacher or dictionary.',
          ],
        },
        {
          title: 'Plans',
          body: [
            'The free plan has daily limits shown in Profile. Paid plans cannot be purchased in this version of the app; any paid terms will be published before purchases are offered.',
          ],
        },
        {
          title: 'Acceptable use',
          body: ['Do not misuse the service, try to access other people’s accounts, or interfere with its operation.'],
        },
        {
          title: 'Governing law',
          body: ['The governing law and jurisdiction have not been specified by the operator yet.'],
        },
      ]}
    />
  );
}
