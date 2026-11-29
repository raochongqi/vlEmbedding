import { Layout, Menu, Typography } from 'antd';
import type { ReactNode } from 'react';

/** 三个视图（左侧导航一一对应）。 */
export type ViewKey = 'search' | 'materials' | 'library';

const MENU_ITEMS: { key: ViewKey; label: string }[] = [
  { key: 'search', label: '检索' },
  { key: 'materials', label: '资料' },
  { key: 'library', label: '库信息' },
];

/** 左侧导航外壳的属性。 */
export interface AppShellProps {
  /** 当前视图 */
  view: ViewKey;
  /** 切换视图 */
  onChange: (view: ViewKey) => void;
  /** 侧栏底部的库统计（每项一行） */
  stats: string[];
  /** 内容区 */
  children: ReactNode;
}

/**
 * 左侧导航外壳（设计件 variant-b.html）。
 *
 * 排版常量取自设计件：侧栏 208px、白色底、右侧 1px 分隔线；
 * 导航项 40px 高、选中态为浅蓝底 + 深蓝字。
 *
 * @param props 视图、切换回调、统计行、内容区
 * @returns 外壳
 */
export default function AppShell({ view, onChange, stats, children }: AppShellProps) {
  return (
    <Layout style={{ minHeight: '100vh' }}>
      <Layout.Sider
        width={208}
        theme="light"
        style={{ borderRight: '1px solid rgba(0, 0, 0, 0.06)', background: '#fff' }}
      >
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 8,
            padding: '20px 24px 16px',
            fontSize: 15,
            fontWeight: 600,
          }}
        >
          <span
            style={{
              width: 24,
              height: 24,
              borderRadius: 6,
              background: '#1677ff',
              color: '#fff',
              display: 'inline-flex',
              alignItems: 'center',
              justifyContent: 'center',
              fontSize: 12,
            }}
          >
            V
          </span>
          向量知识库
        </div>

        <Menu
          mode="inline"
          inlineIndent={12}
          selectedKeys={[view]}
          items={MENU_ITEMS}
          onClick={({ key }) => onChange(key as ViewKey)}
          style={{ borderInlineEnd: 'none', padding: '0 8px' }}
        />

        <div
          style={{
            margin: '16px 24px 0',
            paddingTop: 12,
            borderTop: '1px solid rgba(0, 0, 0, 0.06)',
          }}
        >
          {stats.map((line) => (
            <div key={line}>
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                {line}
              </Typography.Text>
            </div>
          ))}
        </div>
      </Layout.Sider>

      <Layout.Content style={{ padding: '24px 24px 40px', background: '#f5f5f5' }}>
        {children}
      </Layout.Content>
    </Layout>
  );
}
