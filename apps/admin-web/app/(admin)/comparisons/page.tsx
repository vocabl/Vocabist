import type { Metadata } from 'next';
import { Suspense } from 'react';
import { ContentListPage } from '@/components/content/ContentListPage';
import { LoadingRows } from '@/components/ui/states';

export const metadata: Metadata = { title: 'Confused words' };

export default function Page() {
  return (
    <Suspense fallback={<LoadingRows />}>
      <ContentListPage kind="comparisons" />
    </Suspense>
  );
}
