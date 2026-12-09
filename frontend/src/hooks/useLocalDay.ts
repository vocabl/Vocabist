import { useEffect, useState } from 'react';
import { AppState } from 'react-native';
import { localDay } from '@/src/utils/dailyGoal';

/**
 * The device's local day ("YYYY-MM-DD"). It updates at local midnight and when the app
 * returns to the foreground on a new day, so query keys built from it fetch the new day's
 * numbers instead of showing yesterday's cached ones.
 */
export function useLocalDay(): string {
  const [day, setDay] = useState(() => localDay());
  useEffect(() => {
    const check = () => setDay((prev) => {
      const now = localDay();
      return now === prev ? prev : now;
    });
    const sub = AppState.addEventListener('change', (s) => { if (s === 'active') check(); });
    const now = new Date();
    const midnight = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1, 0, 0, 1);
    const timer = setTimeout(check, Math.max(1000, midnight.getTime() - now.getTime()));
    return () => { sub.remove(); clearTimeout(timer); };
  }, [day]);
  return day;
}
