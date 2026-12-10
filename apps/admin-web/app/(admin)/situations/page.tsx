import type { Metadata } from 'next';
import { Suspense } from 'react';
import { ContentListPage } from '@/components/content/ContentListPage';
import { LoadingRows } from '@/components/ui/states';

export const metadata: Metadata = { title: 'Real-world English' };

export default function Page() {
  return (
    <Suspense fallback={<LoadingRows />}>
      <ContentListPage kind="scenarios" />
    </Suspense>
  );
}
