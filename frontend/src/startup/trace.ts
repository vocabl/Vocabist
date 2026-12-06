import { createTrace } from '@/src/startup/startup';

/** App-wide startup trace. Phases appear in `adb logcat` as "[startup] +123ms phase {...}". */
export const trace = createTrace(Date.now, (line) => console.log(line));
