import { Alert, Button, Card, Descriptions, Empty, Flex, Spin, Tag, Typography } from 'antd';

import type { CollectionInfo } from '../types';

/** 库信息页的属性。 */
export interface LibraryViewProps {
  /** 集合信息；空库时为 null */
  info: CollectionInfo | null;
  /** 是否在加载 */
  loading: boolean;
  /** 读取失败的文案 */
  error: string | null;
  /** 重新读取 */
  onReload: () => void;
  /** 资料份数（为空库时兜底展示） */
  fileCount: number;
  /** 资料清单是否读不到（此时不能把「空」当成结论） */
  unavailable?: boolean;
}

/**
 * 库信息页：这个库里到底有什么（知识块、原文数、向量维度、存储位置）。
 *
 * @param props 集合信息、加载态、错误、重载、资料份数
 * @returns 库信息页
 */
export default function LibraryView({
  info,
  loading,
  error,
  onReload,
  fileCount,
  unavailable = false,
}: LibraryViewProps) {
  return (
    <div>
      <Flex justify="space-between" align="flex-end" style={{ marginBottom: 16 }}>
        <Typography.Title level={4} style={{ margin: 0 }}>
          库信息
        </Typography.Title>
        <Button onClick={onReload}>刷新</Button>
      </Flex>

      {error !== null ? (
        <Alert
          type="error"
          showIcon
          style={{ marginBottom: 16 }}
          message="读不到库信息"
          description={error}
        />
      ) : null}

      <Card style={{ borderRadius: 8 }}>
        {loading ? (
          <Spin />
        ) : info === null && unavailable ? (
          <Empty
            description={
              <span style={{ color: 'rgba(0, 0, 0, 0.45)' }}>读不到资料清单，库信息暂时不可信。</span>
            }
          />
        ) : info === null ? (
          <Empty
            description={
              <span style={{ color: 'rgba(0, 0, 0, 0.45)' }}>
                库还是空的（{fileCount} 份资料）。传一份资料进来，这里才会有知识块与维度。
              </span>
            }
          />
        ) : (
          <Descriptions column={2} size="small">
            <Descriptions.Item label="集合">
              <Tag color="blue">{info.collection}</Tag>
            </Descriptions.Item>
            <Descriptions.Item label="向量维度">{info.vector_size}</Descriptions.Item>
            <Descriptions.Item label="知识块">{info.node_count}</Descriptions.Item>
            <Descriptions.Item label="原文数">
              {info.document_count}
              <Typography.Text type="secondary" style={{ fontSize: 12, marginLeft: 6 }}>
                全局计数（不按集合分区）
              </Typography.Text>
            </Descriptions.Item>
            <Descriptions.Item label="存储位置" span={2}>
              <Typography.Text style={{ fontSize: 12 }}>{info.qdrant_url}</Typography.Text>
            </Descriptions.Item>
          </Descriptions>
        )}
      </Card>
    </div>
  );
}
