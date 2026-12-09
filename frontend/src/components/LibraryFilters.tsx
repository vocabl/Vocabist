import React from 'react';
import { View } from 'react-native';
import { ScrollView } from './Scrollable';
import { makeStyles } from '@/src/theme';
import { Chip } from './Chip';
import { SearchField } from './SearchField';
import type { CategoryFacet } from '@/src/utils/library';

type Props = {
  search: string;
  onSearch: (v: string) => void;
  placeholder: string;
  categories: CategoryFacet[];
  category: string | null;
  onCategory: (slug: string | null) => void;
  levels: string[];
  level: string | null;
  onLevel: (lv: string | null) => void;
  testID: string;
};

/** Search box plus category and CEFR chips for the situation and comparison lists. */
export function LibraryFilters({ search, onSearch, placeholder, categories, category, onCategory, levels, level, onLevel,
  testID }: Props) {
  const styles = useStyles();
  return (
    <View style={styles.wrap}>
      <SearchField value={search} onChangeText={onSearch} placeholder={placeholder} testID={`${testID}-search`} />
      {categories.length > 1 ? (
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.row}
          testID={`${testID}-categories`}>
          <Chip label="All" selected={!category} onPress={() => onCategory(null)} testID={`${testID}-category-all`} />
          {categories.map((c) => (
            <Chip key={c.slug} label={c.name} selected={category === c.slug}
              onPress={() => onCategory(category === c.slug ? null : c.slug)}
              accessibilityLabel={`${c.name}${c.count ? `, ${c.count}` : ''}`} testID={`${testID}-category-${c.slug}`} />
          ))}
        </ScrollView>
      ) : null}
      {levels.length > 1 ? (
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.row}
          testID={`${testID}-levels`}>
          <Chip label="All levels" selected={!level} onPress={() => onLevel(null)} testID={`${testID}-level-all`} />
          {levels.map((lv) => (
            <Chip key={lv} label={lv} selected={level === lv} onPress={() => onLevel(level === lv ? null : lv)}
              accessibilityLabel={`Level ${lv}`} testID={`${testID}-level-${lv}`} />
          ))}
        </ScrollView>
      ) : null}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  wrap: { gap: t.spacing.sm, marginTop: t.spacing.md },
  row: { gap: t.spacing.sm, paddingVertical: 2 },
}));
