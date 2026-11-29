import { Alert, App as AntApp, Button, ConfigProvider } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import { useCallback, useEffect, useState } from 'react';

import AppShell, { type ViewKey } from './components/AppShell';
import LibraryView from './components/LibraryView';
import MaterialDetailDrawer from './components/MaterialDetailDrawer';
import MaterialsView from './components/MaterialsView';
import NodeDetailDrawer from './components/NodeDetailDrawer';
import SearchView from './components/SearchView';
import { errorMessage, getCollectionInfo, listFiles } from './api';
import { siderStats } from './format';
import type { CollectionInfo, FileInfo } from './types';

/**
 * 应用入口：主题、语言、全局 message/modal 上下文。
 *
 * `AntApp` 包在页面外层是必须的：`message` / `modal` 的静态方法拿不到主题上下文，
 * 在 React 19 下还会告警；页面内部一律走 `App.useApp()`。
 *
 * @returns 应用
 */
export default function App() {
  return (
    <ConfigProvider
      locale={zhCN}
      button={{ autoInsertSpace: false }}
      theme={{ components: { Menu: { itemMarginBlock: 0 } } }}
    >
      <AntApp>
        <KnowledgeApp />
      </AntApp>
    </ConfigProvider>
  );
}

/**
 * 页面主体：三个视图共用一份资料清单与两个抽屉。
 *
 * 状态放在这里而不是各视图里，是因为"上传完要刷新清单""从检索结果打开资料"
 * 这两件事横跨视图边界。
 *
 * @returns 页面
 */
function KnowledgeApp() {
  const [view, setView] = useState<ViewKey>('search');
  const [files, setFiles] = useState<FileInfo[]>([]);
  const [filesLoading, setFilesLoading] = useState(true);
  const [filesError, setFilesError] = useState<string | null>(null);
  const [info, setInfo] = useState<CollectionInfo | null>(null);
  const [infoLoading, setInfoLoading] = useState(false);
  const [infoError, setInfoError] = useState<string | null>(null);
  const [materialId, setMaterialId] = useState('');
  const [nodeId, setNodeId] = useState('');

  /**
   * 重新读取资料清单。
   */
  const reloadFiles = useCallback(async () => {
    setFilesLoading(true);
    setFilesError(null);
    try {
      setFiles(await listFiles());
    } catch (caught) {
      setFiles([]);
      setFilesError(errorMessage(caught));
    } finally {
      setFilesLoading(false);
    }
  }, []);

  /**
   * 重新读取集合信息。
   *
   * 空库不请求：后端用 404 表达"集合不存在"，而"空库"我们早就知道，
   * 没必要每次打开页面都在控制台留一条 404。
   */
  const reloadInfo = useCallback(async () => {
    if (files.length === 0) {
      setInfo(null);
      setInfoError(null);
      return;
    }
    setInfoLoading(true);
    setInfoError(null);
    try {
      setInfo(await getCollectionInfo());
    } catch (caught) {
      setInfo(null);
      setInfoError(errorMessage(caught));
    } finally {
      setInfoLoading(false);
    }
  }, [files.length]);

  useEffect(() => {
    void reloadFiles();
  }, [reloadFiles]);

  useEffect(() => {
    void reloadInfo();
  }, [reloadInfo]);

  const origin = window.location.origin;
  const unavailable = filesError !== null;
  const stats = siderStats(
    unavailable,
    files.length,
    info?.node_count ?? 0,
    info?.vector_size ?? 0,
  );

  return (
    <AppShell view={view} onChange={setView} stats={stats}>
      {unavailable ? (
        <Alert
          type="error"
          showIcon
          style={{ marginBottom: 16 }}
          message="读不到资料清单"
          description={filesError}
          action={
            <Button size="small" onClick={() => void reloadFiles()}>
              重试
            </Button>
          }
        />
      ) : null}

      {view === 'search' ? (
        <SearchView
          files={files}
          origin={origin}
          onOpenNode={setNodeId}
          onGoUpload={() => setView('materials')}
        />
      ) : null}

      {view === 'materials' ? (
        <MaterialsView
          files={files}
          loading={filesLoading}
          error={filesError}
          onReload={() => void reloadFiles()}
          onOpenMaterial={setMaterialId}
        />
      ) : null}

      {view === 'library' ? (
        <LibraryView
          info={info}
          loading={infoLoading}
          error={infoError}
          onReload={() => void reloadInfo()}
          fileCount={files.length}
          unavailable={unavailable}
        />
      ) : null}

      <MaterialDetailDrawer fileId={materialId} onClose={() => setMaterialId('')} />
      <NodeDetailDrawer
        nodeId={nodeId}
        onClose={() => setNodeId('')}
        onOpenMaterial={(fileId) => {
          setNodeId('');
          setMaterialId(fileId);
        }}
      />
    </AppShell>
  );
}
