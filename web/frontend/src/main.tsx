import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
// antd 的 reset：把浏览器默认的 body 8px 外边距清掉。少了它整个界面会右下各偏 8px，
// 与设计件（卡片 x=232）对不上。
import 'antd/dist/reset.css';

import App from './App';

const container = document.getElementById('root');
if (container === null) throw new Error('缺少 #root 容器');

createRoot(container).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
