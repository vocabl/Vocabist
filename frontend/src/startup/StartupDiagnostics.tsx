import React, { useEffect, useState } from 'react';
import { Pressable, ScrollView, Text, View } from 'react-native';
import { BUILD_ID, diag, trace } from '@/src/startup/trace';

// Plain React Native only: no custom fonts, theme, auth, storage, network or navigation,
// so these render even when every one of those is what failed.

/** Re-render every second; returns the tick count (proves React is rendering). */
function useTick(): number {
  const [n, setN] = useState(0);
  useEffect(() => {
    const id = setInterval(() => setN((x) => x + 1), 1000);
    return () => clearInterval(id);
  }, []);
  return n;
}

/**
 * TEMPORARY. Always-visible strip at the top of the screen, rendered by the root layout
 * on its very first render. If it is not visible, JavaScript never reached React.
 */
export function DiagnosticBanner() {
  const tick = useTick();
  const d = diag.snapshot();
  const last = trace.last();
  return (
    <View
      pointerEvents="none"
      style={{
        position: 'absolute', top: 0, left: 0, right: 0, zIndex: 9999, elevation: 9999,
        backgroundColor: '#B00020', paddingTop: 28, paddingBottom: 6, paddingHorizontal: 10,
      }}
    >
      <Text style={{ color: '#FFFFFF', fontSize: 13, fontWeight: 'bold' }}>
        VOCABIST DIAGNOSTIC {BUILD_ID}
      </Text>
      <Text style={{ color: '#FFFFFF', fontSize: 11 }}>
        tick {tick} | stage {last ? `${last.phase} @${last.t}ms` : 'none'}
      </Text>
      <Text style={{ color: '#FFFFFF', fontSize: 11 }}>
        auth {d.status ?? '-'} | user {d.signedIn ?? '-'} | navReady {d.navReady ?? '-'} | path {d.pathname ?? '-'}
      </Text>
    </View>
  );
}

/**
 * Shown (in every build) when startup has not reached a real screen within the limit.
 * Lists the recorded startup phases and offers a way out, so the app never sits on an
 * unexplained spinner.
 */
export function StallPanel({ onRetry, onContinue, continueLabel }: {
  onRetry: () => void;
  onContinue: (() => void) | null;
  continueLabel: string;
}) {
  useTick();
  const d = diag.snapshot();
  const entries = trace.entries().slice(-14);
  return (
    <View
      testID="startup-stall"
      style={{
        position: 'absolute', top: 0, left: 0, right: 0, bottom: 0, zIndex: 9000, elevation: 9000,
        backgroundColor: '#FDFDFB', paddingTop: 96, paddingHorizontal: 20, paddingBottom: 24,
      }}
    >
      <Text style={{ fontSize: 20, fontWeight: 'bold', color: '#1A1A18', marginBottom: 6 }}>
        Vocabist is taking too long to start
      </Text>
      <Text style={{ fontSize: 14, color: '#3D3D3A', marginBottom: 12 }}>
        Build {BUILD_ID}. If this keeps happening, send a screenshot of this screen.
      </Text>
      <Text style={{ fontSize: 12, color: '#3D3D3A', marginBottom: 8 }}>
        auth {d.status ?? '-'} | user {d.signedIn ?? '-'} | navReady {d.navReady ?? '-'} | path {d.pathname ?? '-'} | segment {d.segment ?? '-'}
      </Text>
      <ScrollView style={{ flex: 1, backgroundColor: '#F4F4F2', borderRadius: 8, padding: 8, marginBottom: 12 }}>
        {entries.map((e, i) => (
          <Text key={i} style={{ fontSize: 11, color: '#1A1A18', fontFamily: 'monospace' }}>
            +{e.t}ms {e.phase} {Object.keys(e.fields).length ? JSON.stringify(e.fields) : ''}
          </Text>
        ))}
      </ScrollView>
      <View style={{ flexDirection: 'row', gap: 12 }}>
        <Pressable
          testID="startup-stall-retry"
          accessibilityRole="button"
          onPress={onRetry}
          style={{ flex: 1, backgroundColor: '#0B2545', paddingVertical: 12, borderRadius: 12, alignItems: 'center' }}
        >
          <Text style={{ color: '#FFFFFF', fontSize: 16, fontWeight: 'bold' }}>Retry</Text>
        </Pressable>
        {onContinue ? (
          <Pressable
            testID="startup-stall-continue"
            accessibilityRole="button"
            onPress={onContinue}
            style={{ flex: 1, backgroundColor: '#E2E8F0', paddingVertical: 12, borderRadius: 12, alignItems: 'center' }}
          >
            <Text style={{ color: '#294A34', fontSize: 16, fontWeight: 'bold' }}>{continueLabel}</Text>
          </Pressable>
        ) : null}
      </View>
    </View>
  );
}
