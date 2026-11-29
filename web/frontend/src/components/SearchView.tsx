import { Alert, App, Button, Card, Flex, Input, Select, Switch, Typography } from 'antd';
import { useState } from 'react';

import { errorMessage, queryKnowledge, type QueryForm } from '../api';
import type { BlockType, FileInfo, QueryResponse } from '../types';
import ResultList from './ResultList';

/** 下拉里「全部…」的哨兵值：空串不会被 antd 当成已选项（会退化成占位符的浅灰字）。 */
const ALL = 'all';

/** 块类型选项。 */
const BLOCK_TYPE_OPTIONS: { value: BlockType; label: string }[] = [
  { value: 'text', label: '文本' },
  { value: 'table', label: '表格' },
  { value: 'image', label: '图片' },
  { value: 'mixed', label: '图文混合' },
];

/** 检索页的属性。 */
export interface SearchViewProps {
  /** 资料清单（作为"按资料过滤"的下拉源） */
  files: FileInfo[];
  /** 打开节点详情 */
  onOpenNode: (nodeId: string) => void;
  /** 切到资料页（顶部"上传资料"入口） */
  onGoUpload: () => void;
  /** 页面 origin（图片 URL 补全用） */
  origin: string;
}

/**
 * 检索页（设计件 variant-b.html 的内容区）。
 *
 * 一次检索只做一件事：把表单变成 `POST /api/user/query`，结果交给 `ResultList`。
 *
 * @param props 资料清单、详情回调、上传入口、origin
 * @returns 检索页
 */
export default function SearchView({ files, onOpenNode, onGoUpload, origin }: SearchViewProps) {
  const { message } = App.useApp();
  const [text, setText] = useState('');
  const [blockType, setBlockType] = useState<BlockType | null>(null);
  const [fileId, setFileId] = useState<string | null>(null);
  const [enhanced, setEnhanced] = useState(true);
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<QueryResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [elapsedMs, setElapsedMs] = useState<number | null>(null);

  /**
   * 执行检索。
   *
   * @param override 选填，覆盖当前输入框文本（`Input.Search` 的 onSearch 会传进来）
   */
  const run = async (override?: string) => {
    const query: QueryForm = {
      text: override ?? text,
      fileId,
      blockType,
      enhanced,
      limit: 10,
    };

    if (!query.text.trim() && !query.fileId && !query.blockType) {
      message.warning('请输入要查的内容，或选择资料 / 块类型');
      return;
    }

    setLoading(true);
    setError(null);
    const startedAt = performance.now();
    try {
      const response = await queryKnowledge(query);
      setResult(response);
      setElapsedMs(performance.now() - startedAt);
    } catch (caught) {
      setResult(null);
      setElapsedMs(null);
      setError(errorMessage(caught));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div>
      <Flex justify="space-between" align="flex-end" style={{ marginBottom: 16 }}>
        <Typography.Title level={4} style={{ margin: 0 }}>
          检索
        </Typography.Title>
        <Button type="primary" size="large" onClick={onGoUpload}>
          上传资料
        </Button>
      </Flex>

      <Card style={{ borderRadius: 8, marginBottom: 16 }} styles={{ body: { padding: 20 } }}>
        <Flex gap={12}>
          <Input
            size="large"
            placeholder="输入要查的内容，例如「容量水位怎么算」"
            value={text}
            onChange={(event) => setText(event.target.value)}
            onPressEnter={() => void run()}
          />
          <Button type="primary" size="large" loading={loading} onClick={() => void run()}>
            检索
          </Button>
        </Flex>

        <Flex align="center" gap={12} style={{ marginTop: 12 }} wrap>
          <Select
            style={{ width: 120 }}
            options={[{ value: ALL, label: '全部块类型' }, ...BLOCK_TYPE_OPTIONS]}
            value={blockType ?? ALL}
            onChange={(value: string) => setBlockType((value === ALL ? null : (value as BlockType)))}
          />
          <Select
            showSearch
            optionFilterProp="label"
            style={{ width: 140 }}
            options={[
              { value: ALL, label: '全部资料' },
              ...files.map((file) => ({
                value: file.file_id,
                label: file.file_name ?? file.file_id,
              })),
            ]}
            value={fileId ?? ALL}
            onChange={(value: string) => setFileId(value === ALL ? null : value)}
          />
          <Flex align="center" gap={8} style={{ marginLeft: 'auto' }}>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              检索增强（重排 + 上下文）
            </Typography.Text>
            <Switch checked={enhanced} onChange={setEnhanced} />
          </Flex>
        </Flex>
      </Card>

      {error !== null ? (
        <Alert
          type="error"
          showIcon
          style={{ marginBottom: 16 }}
          message="检索失败"
          description={error}
        />
      ) : null}

      {result !== null ? (
        <ResultList
          result={result}
          origin={origin}
          onOpenNode={onOpenNode}
          elapsedMs={elapsedMs}
        />
      ) : null}
    </div>
  );
}
