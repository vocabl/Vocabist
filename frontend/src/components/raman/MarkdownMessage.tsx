import React, { useMemo } from 'react';
import { Platform, Text, View } from 'react-native';
import { fontFamily, makeStyles, useTheme } from '@/src/theme';
import {
  formatMathExpression,
  parseMarkdown,
  type BlockNode,
  type InlineNode,
} from '@/src/utils/markdown';

type Props = {
  content: string;
  streaming?: boolean;
  textColor?: string;
  testID?: string;
};

const MONO_FONT = Platform.select({
  ios: 'Menlo',
  android: 'monospace',
  default: 'monospace',
});

/**
 * Safe, native React Native Markdown renderer for Raman AI messages.
 * Uses pure AST parsing (src/utils/markdown.ts) — zero HTML/WebView execution.
 */
export function MarkdownMessage({ content, streaming = false, textColor, testID }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const baseColor = textColor ?? colors.onSurface;
  const blocks = useMemo(() => parseMarkdown(content, { streaming }), [content, streaming]);

  const renderInline = (nodes: InlineNode[], keyPrefix: string): React.ReactNode[] =>
    nodes.map((node, idx) => {
      const key = `${keyPrefix}-${idx}`;
      switch (node.type) {
        case 'text':
          return <React.Fragment key={key}>{node.value}</React.Fragment>;
        case 'bold':
          return (
            <Text key={key} style={styles.bold}>
              {renderInline(node.children, key)}
            </Text>
          );
        case 'italic':
          return (
            <Text key={key} style={styles.italic}>
              {renderInline(node.children, key)}
            </Text>
          );
        case 'bold_italic':
          return (
            <Text key={key} style={styles.boldItalic}>
              {renderInline(node.children, key)}
            </Text>
          );
        case 'strike':
          return (
            <Text key={key} style={styles.strike}>
              {renderInline(node.children, key)}
            </Text>
          );
        case 'code':
          return (
            <Text key={key} style={styles.inlineCode}>
              {node.value}
            </Text>
          );
        case 'math':
          return (
            <Text key={key} style={styles.inlineMath}>
              {formatMathExpression(node.value)}
            </Text>
          );
      }
    });

  const renderBlock = (block: BlockNode, idx: number): React.ReactNode => {
    const key = `b-${idx}`;
    switch (block.type) {
      case 'heading': {
        const headingStyle =
          block.level === 1
            ? styles.h1
            : block.level === 2
              ? styles.h2
              : block.level === 3
                ? styles.h3
                : styles.h4;
        return (
          <Text
            key={key}
            accessibilityRole="header"
            style={[headingStyle, { color: baseColor }]}
          >
            {renderInline(block.children, key)}
          </Text>
        );
      }
      case 'paragraph':
        return (
          <Text key={key} style={[styles.paragraph, { color: baseColor }]}>
            {renderInline(block.children, key)}
          </Text>
        );
      case 'list':
        return (
          <View key={key} style={styles.list}>
            {block.items.map((item, li) => (
              <View
                key={`${key}-i-${li}`}
                style={[styles.listRow, item.indent > 0 && { paddingLeft: item.indent * 16 }]}
              >
                <Text style={[styles.listMarker, { color: colors.brand }]}>
                  {item.ordered ? `${item.number ?? li + 1}.` : '•'}
                </Text>
                <Text style={[styles.listText, { color: baseColor }]}>
                  {renderInline(item.children, `${key}-i-${li}`)}
                </Text>
              </View>
            ))}
          </View>
        );
      case 'blockquote':
        return (
          <View key={key} style={styles.blockquote}>
            <Text style={styles.blockquoteText}>
              {renderInline(block.children, key)}
            </Text>
          </View>
        );
      case 'code_block':
        return (
          <View key={key} style={styles.codeBlock}>
            {block.language ? (
              <Text style={styles.codeLang}>{block.language.toUpperCase()}</Text>
            ) : null}
            <Text style={styles.codeText} selectable>
              {block.value}
            </Text>
          </View>
        );
      case 'math_block':
        return (
          <View key={key} style={styles.mathBlock}>
            <Text style={[styles.mathBlockText, { color: baseColor }]} selectable>
              {formatMathExpression(block.value)}
            </Text>
          </View>
        );
      case 'hr':
        return <View key={key} style={styles.hr} />;
    }
  };

  if (blocks.length === 0) return null;

  return (
    <View style={styles.root} testID={testID}>
      {blocks.map(renderBlock)}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  root: {
    gap: 8,
  },
  h1: {
    fontFamily: fontFamily.displayBold,
    fontSize: 19,
    lineHeight: 25,
    marginTop: 4,
  },
  h2: {
    fontFamily: fontFamily.displayBold,
    fontSize: 17,
    lineHeight: 23,
    marginTop: 3,
  },
  h3: {
    fontFamily: fontFamily.display,
    fontSize: 15,
    lineHeight: 21,
    marginTop: 2,
  },
  h4: {
    fontFamily: fontFamily.semibold,
    fontSize: 14,
    lineHeight: 20,
    marginTop: 2,
  },
  paragraph: {
    fontFamily: fontFamily.regular,
    fontSize: 14,
    lineHeight: 21,
  },
  bold: {
    fontFamily: fontFamily.semibold,
    fontWeight: '600',
  },
  italic: {
    fontStyle: 'italic',
  },
  boldItalic: {
    fontFamily: fontFamily.semibold,
    fontWeight: '600',
    fontStyle: 'italic',
  },
  strike: {
    textDecorationLine: 'line-through',
  },
  inlineCode: {
    fontFamily: MONO_FONT,
    fontSize: 12.5,
    backgroundColor: t.colors.surfaceSecondary,
    color: t.colors.brand,
  },
  inlineMath: {
    fontStyle: 'italic',
    fontFamily: MONO_FONT,
    fontSize: 13,
    color: t.colors.brand,
  },
  list: {
    gap: 5,
    paddingLeft: 2,
  },
  listRow: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: 8,
  },
  listMarker: {
    fontFamily: fontFamily.semibold,
    fontSize: 14,
    lineHeight: 21,
    minWidth: 16,
  },
  listText: {
    flex: 1,
    fontFamily: fontFamily.regular,
    fontSize: 14,
    lineHeight: 21,
  },
  blockquote: {
    borderLeftWidth: 3,
    borderLeftColor: t.colors.brand,
    backgroundColor: t.colors.surfaceSecondary,
    borderRadius: 6,
    paddingVertical: 6,
    paddingHorizontal: 10,
  },
  blockquoteText: {
    fontFamily: fontFamily.regular,
    fontSize: 13.5,
    lineHeight: 20,
    fontStyle: 'italic',
    color: t.colors.onSurfaceTertiary,
  },
  codeBlock: {
    backgroundColor: t.colors.surface,
    borderWidth: 1,
    borderColor: t.colors.border,
    borderRadius: 10,
    paddingHorizontal: 10,
    paddingVertical: 8,
    gap: 4,
  },
  codeLang: {
    fontFamily: fontFamily.semibold,
    fontSize: 10,
    letterSpacing: 0.6,
    color: t.colors.muted,
  },
  codeText: {
    fontFamily: MONO_FONT,
    fontSize: 12.5,
    lineHeight: 18,
    color: t.colors.onSurface,
  },
  mathBlock: {
    backgroundColor: t.colors.surface,
    borderRadius: 10,
    paddingHorizontal: 12,
    paddingVertical: 8,
    alignItems: 'center',
    borderWidth: 1,
    borderColor: t.colors.border,
  },
  mathBlockText: {
    fontFamily: MONO_FONT,
    fontSize: 14,
    lineHeight: 20,
    fontStyle: 'italic',
  },
  hr: {
    height: 1,
    backgroundColor: t.colors.borderStrong,
    marginVertical: 4,
    opacity: 0.55,
  },
}));
