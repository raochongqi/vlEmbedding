import { Alert, Button, Descriptions, Drawer, Spin, Typography } from 'antd';
import { useEffect, useState } from 'react';

import { errorMessage, getNode } from '../api';
import { formatDateTime, stripEmbeddedImages } from '../format';
import type { NodeDetail } from '../types';

/** 节点详情抽屉的属性。 */
export interface NodeDetailDrawerProps {
  /** 节点 ID；空串表示关闭 */
  nodeId: string;
  /** 关闭回调 */
  onClose: () => void;
  /** 打开所属资料 */
  onOpenMaterial: (fileId: string) => void;
}

/**
 * 节点详情抽屉：检索命中的那一块到底长什么样（含它所属的资料入口）。
 *
 * @param props 节点 ID、关闭回调、资料回调
 * @returns 抽屉
 */
export default function NodeDetailDrawer({ nodeId, onClose, onOpenMaterial }: NodeDetailDrawerProps) {
  const [node, setNode] = useState<NodeDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (nodeId === '') {
      setNode(null);
      setError(null);
      return;
    }

    const controller = new AbortController();
    setLoading(true);
    setError(null);

    getNode(nodeId, undefined, controller.signal)
      .then((value) => setNode(value))
      .catch((caught: unknown) => {
        if (controller.signal.aborted) return;
        setError(errorMessage(caught));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => controller.abort();
  }, [nodeId]);

  return (
    <Drawer open={nodeId !== ''} onClose={onClose} width={720} title="知识块详情" destroyOnHidden>
      {error !== null ? <Alert type="error" showIcon message="读不到知识块" description={error} /> : null}

      {loading ? (
        <Spin />
      ) : node !== null ? (
        <>
          <Descriptions size="small" column={2} style={{ marginBottom: 16 }}>
            <Descriptions.Item label="所属资料">
              {node.file_name || node.file_id}
              <Button size="small" type="link" onClick={() => onOpenMaterial(node.file_id)}>
                打开
              </Button>
            </Descriptions.Item>
            <Descriptions.Item label="面包屑">{node.breadcrumb || '—'}</Descriptions.Item>
            <Descriptions.Item label="类型">{node.node_type}</Descriptions.Item>
            <Descriptions.Item label="块">
              {node.block_index + 1} / {node.total_blocks}
            </Descriptions.Item>
            <Descriptions.Item label="重要性">{node.importance_score.toFixed(2)}</Descriptions.Item>
            <Descriptions.Item label="生成时间">{formatDateTime(node.generate_time)}</Descriptions.Item>
          </Descriptions>

          <Typography.Text strong>内容</Typography.Text>
          <pre
            style={{
              marginTop: 8,
              maxHeight: 'calc(100vh - 320px)',
              overflow: 'auto',
              background: '#fafafa',
              border: '1px solid rgba(0, 0, 0, 0.06)',
              borderRadius: 6,
              padding: 12,
              fontSize: 12,
              lineHeight: 1.6,
              whiteSpace: 'pre-wrap',
              wordBreak: 'break-word',
            }}
          >
            {stripEmbeddedImages(node.content)}
          </pre>
        </>
      ) : null}
    </Drawer>
  );
}
