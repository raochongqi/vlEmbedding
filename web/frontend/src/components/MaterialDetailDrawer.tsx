import { Alert, Descriptions, Drawer, Spin, Typography } from 'antd';
import { useEffect, useState } from 'react';

import { errorMessage, getFile } from '../api';
import { fileKind, formatDateTime, formatLength, stripEmbeddedImages } from '../format';
import type { FileDetail } from '../types';

/** 资料详情抽屉的属性。 */
export interface MaterialDetailDrawerProps {
  /** 资料 ID；空串表示关闭 */
  fileId: string;
  /** 关闭回调 */
  onClose: () => void;
}

/**
 * 资料详情抽屉：元信息 + 解析出来的 Markdown 原文。
 *
 * 原文里的图片是 base64 内嵌的，直接渲染会让 DOM 里塞进几 MB 字符串，
 * 所以先用 `stripEmbeddedImages` 换成一行占位——需要看图请到检索结果里点缩略图。
 *
 * @param props 资料 ID 与关闭回调
 * @returns 抽屉
 */
export default function MaterialDetailDrawer({ fileId, onClose }: MaterialDetailDrawerProps) {
  const [detail, setDetail] = useState<FileDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (fileId === '') {
      setDetail(null);
      setError(null);
      return;
    }

    const controller = new AbortController();
    setLoading(true);
    setError(null);

    getFile(fileId, undefined, controller.signal)
      .then((value) => setDetail(value))
      .catch((caught: unknown) => {
        if (controller.signal.aborted) return;
        setError(errorMessage(caught));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => controller.abort();
  }, [fileId]);

  return (
    <Drawer
      open={fileId !== ''}
      onClose={onClose}
      width={720}
      title={detail?.file_name ?? '资料详情'}
      destroyOnHidden
    >
      {error !== null ? <Alert type="error" showIcon message="读不到资料详情" description={error} /> : null}

      {loading ? (
        <Spin />
      ) : detail !== null ? (
        <>
          <Descriptions size="small" column={2} style={{ marginBottom: 16 }}>
            <Descriptions.Item label="类型">{fileKind(detail.file_name)}</Descriptions.Item>
            <Descriptions.Item label="知识块">{detail.node_count}</Descriptions.Item>
            <Descriptions.Item label="原文长度">{formatLength(detail.content_length)}</Descriptions.Item>
            <Descriptions.Item label="入库时间">{formatDateTime(detail.create_time)}</Descriptions.Item>
            <Descriptions.Item label="资料 ID" span={2}>
              <Typography.Text copyable style={{ fontSize: 12 }}>
                {detail.file_id}
              </Typography.Text>
            </Descriptions.Item>
          </Descriptions>

          <Typography.Text strong>解析后的原文</Typography.Text>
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
            {stripEmbeddedImages(detail.content)}
          </pre>
        </>
      ) : null}
    </Drawer>
  );
}
