import { Button, Card, Empty, Flex, Tag, Typography } from 'antd';

import { imageUrl } from '../api';
import { stripEmbeddedImages } from '../format';
import type { QueryResponse, QueryResult } from '../types';

/** 「enhanced」标签的样式（设计件：浅蓝底 + 1px 蓝描边）。 */
const ENHANCED_TAG_STYLE = {
  background: '#e6f4ff',
  borderColor: '#91caff',
  color: '#0958d9',
} as const;

/** 类型 / 块序号标签的样式（设计件：白底 + 1px 灰描边 + 4px 圆角）。 */
const CHIP_STYLE = {
  background: '#fff',
  borderColor: '#d9d9d9',
  borderRadius: 4,
} as const;

/** 结果列表的属性。 */
export interface ResultListProps {
  /** 检索响应 */
  result: QueryResponse;
  /** 页面 origin（图片 URL 补全用） */
  origin: string;
  /** 打开节点详情 */
  onOpenNode: (nodeId: string) => void;
  /** 检索用时（毫秒） */
  elapsedMs: number | null;
}

/**
 * 检索结果列表。
 *
 * 一条结果的组成（设计件 variant-b.html）：分数徽标 / 来源文件 › 面包屑 /
 * 类型与块序号标签 / 正文 / 图片缩略 / 查看详情。
 *
 * @param props 结果、origin、详情回调、用时
 * @returns 结果卡片
 */
export default function ResultList({ result, origin, onOpenNode, elapsedMs }: ResultListProps) {
  const elapsed = elapsedMs === null ? '' : ` · 用时 ${Math.round(elapsedMs)} ms`;

  return (
    <Card styles={{ body: { padding: '16px 20px' } }} style={{ borderRadius: 8 }}>
      <Flex justify="space-between" align="center" style={{ marginBottom: 4 }}>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          找到 {result.total} 条结果{elapsed}
        </Typography.Text>
        {result.enhanced ? <Tag style={ENHANCED_TAG_STYLE}>enhanced</Tag> : null}
      </Flex>
      {result.results.length === 0 ? (
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={
            <span style={{ color: 'rgba(0, 0, 0, 0.45)' }}>
              没有找到相关内容。换个说法，或者先把资料传进来。
            </span>
          }
        />
      ) : (
        result.results.map((item, index) => (
          <ResultRow
            key={item.node_id}
            item={item}
            origin={origin}
            onOpenNode={onOpenNode}
            last={index === result.results.length - 1}
          />
        ))
      )}
    </Card>
  );
}

/** 单条结果。 */
interface ResultRowProps {
  item: QueryResult;
  origin: string;
  onOpenNode: (nodeId: string) => void;
  last: boolean;
}

/**
 * 一条检索结果。
 *
 * @param props 结果项与回调
 * @returns 行
 */
function ResultRow({ item, origin, onOpenNode, last }: ResultRowProps) {
  // 图片块的正文就是 base64 data URI：直接渲染会把一屏变成几百 KB 的乱码，
  // 换成一句话，图本身在左边的缩略图里。
  const text = stripEmbeddedImages(item.content).trim();

  return (
    <div
      style={{
        display: 'flex',
        gap: 12,
        alignItems: 'flex-start',
        padding: '12px 0',
        borderBottom: last ? 'none' : '1px solid rgba(0, 0, 0, 0.06)',
      }}
    >
      <div
        style={{
          width: 34,
          height: 34,
          flex: 'none',
          borderRadius: 6,
          background: '#e6f4ff',
          color: '#0958d9',
          fontSize: 12,
          fontWeight: 600,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          fontVariantNumeric: 'tabular-nums',
        }}
      >
        {item.score.toFixed(2)}
      </div>

      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
          <Typography.Text strong>{item.file_name || item.file_id}</Typography.Text>
          {item.breadcrumb ? (
            <>
              <Typography.Text type="secondary">›</Typography.Text>
              <Typography.Text type="secondary">{item.breadcrumb}</Typography.Text>
            </>
          ) : null}
          <Tag style={CHIP_STYLE}>{item.block_type}</Tag>
          <Tag style={CHIP_STYLE}>
            块 {item.block_index + 1} / {item.total_blocks}
          </Tag>
        </div>

        <div style={{ display: 'flex', gap: 12, marginTop: 6 }}>
          {item.image_uris.length > 0 ? (
            <img
              src={imageUrl(item.image_uris[0], origin)}
              alt={item.breadcrumb || item.file_name}
              style={{
                width: 56,
                height: 42,
                flex: 'none',
                objectFit: 'cover',
                borderRadius: 4,
                border: '1px solid rgba(0, 0, 0, 0.06)',
              }}
            />
          ) : null}
          <Typography.Paragraph
            type="secondary"
            style={{ margin: 0 }}
            ellipsis={{ rows: 2 }}
          >
            {text !== '' ? text : '（图片块，见左侧缩略图）'}
          </Typography.Paragraph>
        </div>

        <Button size="small" type="text" style={{ paddingInline: 0, marginTop: 4 }} onClick={() => onOpenNode(item.node_id)}>
          查看详情
        </Button>
      </div>
    </div>
  );
}
