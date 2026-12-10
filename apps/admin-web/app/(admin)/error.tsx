'use client';

import { ErrorState } from '@/components/ui/states';

// A server error's message is never shown (it could contain internals): a fixed text instead.
export default function AdminError({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return <ErrorState title="This page failed to load" error={new Error('An unexpected error occurred. Try again.')} onRetry={reset} />;
}
