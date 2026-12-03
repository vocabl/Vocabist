import React from 'react';
import { View } from 'react-native';
import { useRouter, type Href } from 'expo-router';
import { useQuery } from '@tanstack/react-query';
import { makeStyles } from '@/src/theme';
import { InlineNotice } from '@/src/components/InlineNotice';
import { ListRow } from '@/src/components/ListRow';
import { Screen, ScreenHeader } from '@/src/components/Screen';
import { SectionHeader } from '@/src/components/SectionHeader';
import { Skeleton } from '@/src/components/Skeleton';
import { Icon } from '@/src/components/Icon';
import { api } from '@/src/api/client';

type Topic = { slug: string; name: string; icon: string; description: string; word_count: number };
type Mission = { total_words: number; review_count: number; new_count: number };

export default function Practice() {
  const styles = useStyles();
  const router = useRouter();
  const go = (href: string) => router.push(href as Href);

  const missionQ = useQuery({ queryKey: ['mission'], queryFn: () => api<Mission>('/mission') });
  const topicsQ = useQuery({ queryKey: ['topics'], queryFn: () => api<{ topics: Topic[] }>('/topics'), staleTime: 10 * 60_000 });

  const m = missionQ.data;
  const missionSub = missionQ.isLoading
    ? 'Loading…'
    : m
    ? m.total_words > 0
      ? `${m.total_words} words · ${m.review_count} to review · ${m.new_count} new`
      : "You've finished today's plan"
    : "Couldn't load today's plan";

  return (
    <Screen
      testID="practice-screen"
      refreshing={missionQ.isRefetching}
      onRefresh={() => { missionQ.refetch(); topicsQ.refetch(); }}
    >
      <ScreenHeader title="Practice" subtitle="Choose what to work on today." />

      <ListRow
        testID="learn-mission-card"
        icon="play-circle-outline"
        title="Today's session"
        subtitle={missionSub}
        onPress={() => go('/session?source=mission')}
      />

      <View style={styles.section}>
        <SectionHeader title="Ways to learn" />
        <View style={styles.list}>
          <ListRow testID="review-card" icon="clock-outline" title="Review" subtitle="Words that are due or slipping" onPress={() => go('/review')} />
          <ListRow testID="read-learn-card" icon="book-open-page-variant" title="Read and learn" subtitle="Tap words in short articles" onPress={() => go('/read')} />
          <ListRow testID="learn-anything-card" icon="file-import-outline" tone="neutral" title="Learn from your text" subtitle="Paste text or upload a PDF" onPress={() => go('/import')} />
          <ListRow testID="visual-capture-card" icon="camera-outline" tone="neutral" title="Capture words" subtitle="Scan a textbook page or your notes" onPress={() => go('/visual-capture')} />
          <ListRow testID="exams-card" icon="school-outline" tone="neutral" title="Exam preparation" subtitle="Word lists for your target exam" onPress={() => go('/exams')} />
        </View>
      </View>

      <View style={styles.section}>
        <SectionHeader title="Practise by topic" />
        {topicsQ.isLoading ? (
          <View style={styles.list}>
            <Skeleton height={72} rounded={20} /><Skeleton height={72} rounded={20} />
          </View>
        ) : topicsQ.isError ? (
          <InlineNotice message="Couldn't load topics." action={{ label: 'Retry', onPress: () => topicsQ.refetch() }} />
        ) : (
          <View style={styles.list}>
            {topicsQ.data?.topics.map((t) => (
              <ListRow
                key={t.slug}
                testID={`topic-practice-${t.slug}`}
                icon={t.icon as React.ComponentProps<typeof Icon>['name']}
                title={t.name}
                subtitle={`${t.word_count} words`}
                onPress={() => go(`/session?source=topic&ref=${t.slug}`)}
                accessibilityHint="Starts a practice session for this topic"
              />
            ))}
          </View>
        )}
      </View>
    </Screen>
  );
}

const useStyles = makeStyles((t) => ({
  section: { marginTop: t.layout.sectionGap },
  list: { gap: t.spacing.md },
}));
