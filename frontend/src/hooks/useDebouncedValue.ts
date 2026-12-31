import { useEffect, useState } from 'react';

/**
 * Returns a debounced copy of `value` after `delayMs` of inactivity.
 * Used with React Query keys + AbortSignal to prevent request storms on every keystroke.
 */
export function useDebouncedValue<T>(value: T, delayMs = 300): T {
  const [debounced, setDebounced] = useState<T>(value);
  useEffect(() => {
    const id = setTimeout(() => setDebounced(value), delayMs);
    return () => clearTimeout(id);
  }, [value, delayMs]);
  return debounced;
}
