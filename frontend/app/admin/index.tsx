import React from 'react';
import { View, RefreshControl, StyleSheet } from 'react-native';
import { useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQuery } from '@tanstack/react-query';
import { useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Card } from '@/src/components/Card';
import { EmptyState } from '@/src/components/EmptyState';
import { Icon } from '@/src/components/Icon';
import { adminApi, useIsAdmin } from '@/src/api/admin';
import { AdminHeader, Loading, StatusBadge, adminStyles } from '@/src/components/admin/AdminUI';
import { ScrollView } from '@/src/components/Scrollable';

function StatBox({ value, label, color }: { value: number | string; label: string; color?: string }) {
  const { colors: c } = useTheme();
  return (
    <View style={boxStyles.box}>
      <AppText weight="semibold" size={22} color={color}>{value}</AppText>
      <AppText size={11} color={c.muted}>{label}</AppText>
    </View>
  );
}

const NAV = [
  // Vocabulary
  { href: '/admin/review', perm: 'content.read', icon: 'clipboard-check-outline', title: 'Review Queue', sub: 'Approve AI-generated words', section: 'Vocabulary' },
  { href: '/admin/prereview', perm: 'content.read', icon: 'robot-outline', title: 'NVIDIA pre-review', sub: 'AI advice before your review (never publishes)', section: 'Vocabulary' },
  { href: '/admin/library', perm: 'content.read', icon: 'bookshelf', title: 'Content library', sub: 'Preview, import and review situations and confused words', section: 'Vocabulary' },
  { href: '/admin/scenarios', perm: 'content.read', icon: 'forum-outline', title: 'Scenarios', sub: 'Review real-world English situations', section: 'Vocabulary' },
  { href: '/admin/comparisons', perm: 'content.read', icon: 'call-split', title: 'Confused words', sub: 'Review word comparisons', section: 'Vocabulary' },
  { href: '/admin/content', perm: 'content.read', icon: 'headphones', title: 'Listening & drills', sub: 'Review listening, Listen and Repeat and word collections', section: 'Vocabulary' },
  { href: '/admin/jobs', perm: 'ai.read', icon: 'cog-sync-outline', title: 'Vocabulary Generator', sub: 'Bulk AI generation & jobs', section: 'Vocabulary' },
  { href: '/admin/embeddings', perm: 'ai.read', icon: 'vector-combine', title: 'Embeddings', sub: 'Semantic search vectors', section: 'Vocabulary' },
  // AI
  { href: '/admin/insights', perm: 'ai.read', icon: 'chart-timeline-variant-shimmer', title: 'Model Insights', sub: 'Performance, latency, quality', section: 'AI' },
  { href: '/admin/providers', perm: 'dashboard.read', icon: 'shield-check-outline', title: 'Provider readiness', sub: 'Speech, AI, email, purchases, sign-in', section: 'AI' },
  { href: '/admin/models', perm: 'ai.read', icon: 'chip', title: 'Providers & Models', sub: 'NVIDIA hosted inference', section: 'AI' },
  { href: '/admin/routing', perm: 'ai.read', icon: 'call-split', title: 'Task Routing', sub: 'Model routing & fallback', section: 'AI' },
  { href: '/admin/usage', perm: 'ai.read', icon: 'chart-line', title: 'AI Usage', sub: 'Requests, tokens, fallbacks', section: 'AI' },
  { href: '/admin/budgets', perm: 'ai.read', icon: 'gauge', title: 'AI Budgets', sub: 'Daily token limits, used and reserved tokens', section: 'AI' },
  { href: '/admin/health', perm: 'ai.read', icon: 'heart-pulse', title: 'AI Model Health', sub: 'Auto-Pinger, availability checks, latency', section: 'AI' },
  { href: '/admin/benchmark', perm: 'ai.read', icon: 'speedometer', title: 'Benchmark', sub: 'Latest completed model benchmark', section: 'AI' },
] as const;

export default function AdminDashboard() {
  const styles = adminStyles();
  const { colors: c } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const { can, me } = useIsAdmin();
  // Admin 2.0: menu items follow the permissions the backend reports; the backend refuses the rest anyway.
  const q = useQuery({ queryKey: ['admin-dashboard'], queryFn: adminApi.dashboard, enabled: can('dashboard.read') });
  const d = q.data;
  const nav = NAV.filter((n) => can(n.perm));

  return (
    <ScrollView
      style={styles.scroll}
      contentContainerStyle={[styles.content, { paddingTop: insets.top + 8, paddingBottom: insets.bottom + 40 }]}
      refreshControl={<RefreshControl refreshing={q.isFetching && !q.isLoading} onRefresh={q.refetch} tintColor={c.brand} />}
    >
      <AdminHeader title="Admin Control Center" subtitle="Vocabist AI Platform" />
      <AppText size={12} color={c.muted} testID="admin-roles" accessibilityLabel={`Your admin roles: ${(me?.roles ?? []).join(', ') || 'none'}`}>
        {(me?.roles ?? []).length ? `Roles: ${(me?.roles ?? []).map((r) => r.replace(/_/g, ' ')).join(', ')}` : 'No admin role assigned'}
        {' · Grants, support actions and protected-model changes are in the admin web.'}
      </AppText>

      {!can('dashboard.read') ? (
        <EmptyState
          testID="admin-no-role"
          icon="shield-lock-outline"
          title="No admin permissions"
          description={(me?.configuration_problems ?? [])[0] ?? 'Your account has no admin role. A super admin assigns roles on the server.'}
        />
      ) : q.isLoading ? (
        <Loading />
      ) : q.isError || !d ? (
        <EmptyState
          testID="admin-dashboard-error"
          icon="alert-circle-outline"
          title="Couldn't load dashboard"
          description="Check your connection or admin permissions, then try again."
          action={{ label: 'Retry', onPress: () => { void q.refetch(); }, testID: 'admin-dashboard-retry' }}
        />
      ) : (
        <>
          {/* Vocabulary */}
          <AppText weight="medium" size={15} style={styles.sectionTitle}>Vocabulary</AppText>
          <Card padded style={{ padding: 12 }}>
            <View style={boxStyles.grid}>
              <StatBox value={d.vocabulary.total} label="Total" />
              <StatBox value={d.vocabulary.published} label="Published" color={c.success} />
              <StatBox value={d.vocabulary.review} label="In review" color={c.warning} />
              <StatBox value={d.vocabulary.ai_generated} label="AI-generated" />
              <StatBox value={d.vocabulary.draft} label="Draft" />
              <StatBox value={d.vocabulary.archived} label="Archived" />
            </View>
          </Card>

          {/* AI today */}
          <AppText weight="medium" size={15} style={styles.sectionTitle}>AI activity</AppText>
          <Card padded style={{ padding: 12 }}>
            <View style={boxStyles.grid}>
              <StatBox value={d.ai.requests_today} label="Requests today" />
              <StatBox value={`${d.ai.success_rate}%`} label="Success rate" color={c.success} />
              <StatBox value={`${d.ai.fallback_rate}%`} label="Fallback rate" color={c.warning} />
              <StatBox value={d.ai.avg_latency_ms ?? '—'} label="Avg ms" />
              <StatBox value={d.jobs.running} label="Jobs running" />
              <StatBox value={d.jobs.completed} label="Jobs done" color={c.success} />
            </View>
          </Card>

          {/* Provider health */}
          <AppText weight="medium" size={15} style={styles.sectionTitle}>Provider health</AppText>
          <Card padded style={{ padding: 12, gap: 8 }}>
            {d.providers.map((m) => (
              <View key={m.key} style={boxStyles.healthRow}>
                <View style={{ flex: 1 }}>
                  <AppText size={13} weight="medium">{m.display_name}</AppText>
                  <AppText size={11} color={c.muted}>{m.provider}</AppText>
                </View>
                <StatusBadge status={m.status} />
              </View>
            ))}
          </Card>

          {/* Navigation */}
          {['Vocabulary', 'AI'].filter((section) => nav.some((n) => n.section === section)).map((section) => (
            <React.Fragment key={section}>
              <AppText weight="medium" size={15} style={styles.sectionTitle}>{section}</AppText>
              <View style={{ gap: 8 }}>
                {nav.filter((n) => n.section === section).map((n) => (
                  <Card key={n.href} onPress={() => router.push(n.href as any)} style={boxStyles.navCard} testID={`admin-nav-${n.title}`}
                    accessibilityLabel={`${n.title}. ${n.sub}`}>
                    <View style={boxStyles.navIcon}><Icon name={n.icon as any} size={20} color={c.brand} /></View>
                    <View style={{ flex: 1 }}>
                      <AppText weight="medium" size={15}>{n.title}</AppText>
                      <AppText size={12} color={c.muted}>{n.sub}</AppText>
                    </View>
                    <Icon name="chevron-right" size={20} color={c.muted} />
                  </Card>
                ))}
              </View>
            </React.Fragment>
          ))}
        </>
      )}
    </ScrollView>
  );
}

const boxStyles = StyleSheet.create({
  grid: { flexDirection: 'row', flexWrap: 'wrap' },
  box: { width: '33.3%', paddingVertical: 8, alignItems: 'center' },
  healthRow: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  navCard: { flexDirection: 'row', alignItems: 'center', gap: 12, padding: 14 },
  navIcon: { width: 40, height: 40, borderRadius: 10, backgroundColor: 'rgba(135,146,165,0.16)', alignItems: 'center', justifyContent: 'center' },
});
