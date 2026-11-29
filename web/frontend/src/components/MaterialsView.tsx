import { Alert, App, Button, Card, Empty, Flex, Progress, Space, Table, Tag, Typography, Upload } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useRef, useState } from 'react';

import { DEFAULT_COLLECTION, deleteFile, errorMessage, uploadFile } from '../api';
import { ACCEPT_ATTRIBUTE, ACCEPTED_EXTENSIONS, MAX_UPLOAD_BYTES } from '../constants';
import { formatBytes } from '../format';
import { deleteConfirmText, mapFileRows, type MaterialRow } from '../materials';
import type { FileInfo } from '../types';

/** 上传队列一项的状态。 */
type UploadStatus = 'waiting' | 'uploading' | 'done' | 'error';

/** 上传队列一项。 */
interface QueueItem {
  id: string;
  name: string;
  status: UploadStatus;
  /** 0–100 */
  percent: number;
  message: string;
}

/** 资料页的属性。 */
export interface MaterialsViewProps {
  /** 资料清单 */
  files: FileInfo[];
  /** 是否在加载 */
  loading: boolean;
  /** 读取清单失败的文案 */
  error: string | null;
  /** 重新读取清单 */
  onReload: () => void;
  /** 打开资料详情 */
  onOpenMaterial: (fileId: string) => void;
}

/**
 * 资料页：清单 + 入库 + 删除。
 *
 * 写入的三条边界直接写在界面上（不藏）：原件不入库、准入由服务端判、删除是完整绑定。
 *
 * @param props 清单、加载态、错误、重载、详情回调
 * @returns 资料页
 */
export default function MaterialsView({ files, loading, error, onReload, onOpenMaterial }: MaterialsViewProps) {
  const { message, modal } = App.useApp();
  const [items, setItems] = useState<QueueItem[]>([]);
  const pending = useRef<{ id: string; file: File }[]>([]);
  const busy = useRef(false);

  const rows = mapFileRows(files);

  /**
   * 就地更新队列里的一项。
   *
   * @param id 队列项 id
   * @param patch 需要覆盖的字段
   */
  const update = (id: string, patch: Partial<QueueItem>) => {
    setItems((previous) => previous.map((item) => (item.id === id ? { ...item, ...patch } : item)));
  };

  /**
   * 串行消费队列：一次只入库一份，避免后端同时编码多份文件。
   */
  const drain = async () => {
    if (busy.current) return;
    busy.current = true;

    try {
      for (;;) {
        const next = pending.current.shift();
        if (next === undefined) break;

        update(next.id, { status: 'uploading', percent: 0, message: '正在上传…' });
        let settled = false;

        try {
          await uploadFile(next.file, DEFAULT_COLLECTION, {
            onEvent: (event) => {
              if (event.stage === 'processing') {
                update(next.id, {
                  percent: Math.min(95, Math.max(5, event.progress * 100)),
                  message: event.message,
                });
                return;
              }
              settled = true;
              if (event.stage === 'done') {
                update(next.id, {
                  status: 'done',
                  percent: 100,
                  message: `已入库 ${event.node_count} 个知识块`,
                });
                onReload();
              } else {
                update(next.id, { status: 'error', message: event.message });
              }
            },
          });
          if (!settled) {
            update(next.id, {
              status: 'error',
              message: '事件流结束了但没有结果，请到服务端日志确认',
            });
          }
        } catch (caught) {
          update(next.id, { status: 'error', message: errorMessage(caught) });
        }
      }
    } finally {
      busy.current = false;
      if (pending.current.length > 0) void drain();
    }
  };

  /**
   * 入队（含同名确认）。
   *
   * @param file 待入库文件
   */
  const enqueue = (file: File) => {
    const id = `${file.name}-${file.size}-${items.length}-${Date.now()}`;
    setItems((previous) => [
      ...previous,
      { id, name: file.name, status: 'waiting', percent: 0, message: '排队中' },
    ]);
    pending.current.push({ id, file });
    void drain();
  };

  /**
   * 预检 → 同名确认 → 入队。
   *
   * @param file 用户选中的文件
   */
  const accept = (file: File) => {
    const extension = file.name.includes('.') ? file.name.split('.').pop()?.toLowerCase() ?? '' : '';
    if (!(ACCEPTED_EXTENSIONS as readonly string[]).includes(extension)) {
      message.warning(`不支持的文件类型：${file.name}（支持 ${ACCEPTED_EXTENSIONS.join(' / ')}）`);
      return;
    }
    if (file.size > MAX_UPLOAD_BYTES) {
      message.warning(`${file.name} 超过 ${formatBytes(MAX_UPLOAD_BYTES)} 上限`);
      return;
    }

    const duplicate = files.some((existing) => existing.file_name === file.name);
    if (!duplicate) {
      enqueue(file);
      return;
    }

    modal.confirm({
      title: '库里已有同名资料',
      content: `「${file.name}」与库中已有的资料同名。继续入库会新增第二份索引（检索会同时命中两份）；要替换的话，请先删掉旧的那份。`,
      okText: '继续入库',
      cancelText: '取消',
      onOk: () => enqueue(file),
    });
  };

  /**
   * 删除一份资料（二次确认写明知识块数量与不可恢复）。
   *
   * @param row 表格行
   */
  const remove = (row: MaterialRow) => {
    modal.confirm({
      title: '删除资料',
      content: deleteConfirmText(1, row.nodeCount),
      okText: '删除这份资料',
      okType: 'danger',
      cancelText: '取消',
      onOk: async () => {
        try {
          const result = await deleteFile(row.fileId);
          message.success(`已删除，移除了 ${result.removed_count} 个知识块`);
          onReload();
        } catch (caught) {
          message.error(errorMessage(caught));
        }
      },
    });
  };

  const columns: ColumnsType<MaterialRow> = [
    { title: '文件名', dataIndex: 'fileName', key: 'fileName', render: (value: string) => <Typography.Text strong>{value}</Typography.Text> },
    {
      title: '类型',
      dataIndex: 'kind',
      key: 'kind',
      width: 96,
      render: (value: string) => <Tag color="blue">{value}</Tag>,
    },
    { title: '知识块', dataIndex: 'nodeCount', key: 'nodeCount', width: 96 },
    { title: '原文长度', dataIndex: 'length', key: 'length', width: 120 },
    {
      title: '入库时间',
      dataIndex: 'createdAt',
      key: 'createdAt',
      width: 168,
      render: (value: string) => <Typography.Text type="secondary">{value}</Typography.Text>,
    },
    {
      title: '操作',
      key: 'actions',
      width: 150,
      render: (_: unknown, row: MaterialRow) => (
        <Space size={0}>
          <Button size="small" type="link" onClick={() => onOpenMaterial(row.fileId)}>
            详情
          </Button>
          <Button size="small" type="link" danger onClick={() => remove(row)}>
            删除
          </Button>
        </Space>
      ),
    },
  ];

  return (
    <div>
      <Flex justify="space-between" align="flex-end" style={{ marginBottom: 16 }}>
        <Typography.Title level={4} style={{ margin: 0 }}>
          资料
        </Typography.Title>
        <Upload
          multiple
          showUploadList={false}
          accept={ACCEPT_ATTRIBUTE}
          beforeUpload={(file) => {
            accept(file as File);
            return Upload.LIST_IGNORE;
          }}
        >
          <Button type="primary" size="large">
            上传资料
          </Button>
        </Upload>
      </Flex>

      {items.length > 0 ? (
        <Card
          style={{ borderRadius: 8, marginBottom: 16 }}
          title="入库进度"
          extra={
            <Button size="small" type="link" onClick={() => setItems((previous) => previous.filter((item) => item.status === 'uploading' || item.status === 'waiting'))}>
              清除已完成
            </Button>
          }
        >
          <Space direction="vertical" size={12} style={{ width: '100%' }}>
            {items.map((item) => (
              <div key={item.id}>
                <Flex justify="space-between" style={{ marginBottom: 4 }}>
                  <Typography.Text>{item.name}</Typography.Text>
                  <Typography.Text type={item.status === 'error' ? 'danger' : 'secondary'} style={{ fontSize: 12 }}>
                    {item.message}
                  </Typography.Text>
                </Flex>
                <Progress
                  percent={item.percent}
                  size="small"
                  status={
                    item.status === 'error' ? 'exception' : item.status === 'done' ? 'success' : 'active'
                  }
                />
              </div>
            ))}
          </Space>
        </Card>
      ) : null}

      {error !== null ? (
        <Alert
          type="error"
          showIcon
          style={{ marginBottom: 16 }}
          message="读不到资料清单"
          description={error}
          action={
            <Button size="small" onClick={onReload}>
              重试
            </Button>
          }
        />
      ) : null}

      <Card style={{ borderRadius: 8 }} styles={{ body: { padding: '16px 20px 4px' } }}>
        <Flex justify="space-between" align="center" style={{ marginBottom: 12 }}>
          <Space size={8}>
            <Typography.Text strong>资料</Typography.Text>
            <Tag>{files.length} 份</Tag>
          </Space>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            原件不入库：删除后需要重新上传
          </Typography.Text>
        </Flex>

        {!loading && files.length === 0 && error === null ? (
          <Empty
            description={
              <span style={{ color: 'rgba(0, 0, 0, 0.45)' }}>
                知识库还是空的。把 PDF、Markdown、Excel、Word 或图片放进来，检索就能查到它。
                <br />
                原件不入库（只留解析出来的内容），删除后需要重新上传。
              </span>
            }
          />
        ) : (
          <Table<MaterialRow>
            rowKey="key"
            columns={columns}
            dataSource={rows}
            loading={loading}
            pagination={false}
            size="middle"
          />
        )}
      </Card>
    </div>
  );
}
