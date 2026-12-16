P2M Desktop 1.0.1（Windows x64）
================================

一、安装
1. 双击 P2M-Desktop-1.0.1-x64.exe。
2. 选择安装目录，桌面和开始菜单会生成 P2M Desktop。
3. 首次启动默认连接：http://192.168.3.247:12302
4. 如果服务端还没启动，先启动 Docker；本机可访问：
   http://127.0.0.1:12302
   http://192.168.3.247:12302

二、改服务地址
默认地址写死在安装包里，正式部署建议用配置文件改，不需要重新打包。
配置文件位置：

   %APPDATA%\p2m-desktop\desktop-config.json

内容示例：

   {
     "url": "http://192.168.3.247:12302"
   }

改完关闭并重新打开桌面端。也可以用环境变量临时覆盖：

   set P2M_DESKTOP_URL=http://127.0.0.1:12302
   "P2M Desktop.exe"

三、桌面模式说明
- 桌面壳会自动在每个 API 请求带 X-Client-Type: desktop-exe。
- 后端只把这个值放进 request.state，用于 UI 分流，不参与登录、权限或 IPC 判定。
- 浏览器访问不带这个头，仍然走完整网页布局。
- 桌面模式隐藏了 29 项侧边栏，只保留首页、待办、番茄、视频、转写、AI Agent、设置入口。
- 伪造这个 Header 最多看到精简布局，不会获得任何特权。

四、验证方式
浏览器直接访问：
   http://192.168.3.247:12302/api/client-info
返回 {"client_type":"web"}

带 Header 访问：
   curl -H "X-Client-Type: desktop-exe" http://192.168.3.247:12302/api/client-info
返回 {"client_type":"desktop-exe"}

五、常见问题
1. Windows 提示“未知发布者”：安装包没有做代码签名，选择“更多信息 -> 仍要运行”。
2. 打开后提示连不上：确认 Docker 的 frontend/backend 已启动，端口 12302 没有被防火墙拦截；也确认配置文件里的 IP 是当前服务机 IP。
3. 页面能打开但所有操作卡住、视频点了不出画面：先检查 Docker Desktop 是否正常（不是只看容器窗口）。
   在 PowerShell 执行：
      docker version
      docker ps
   如果 docker version 报 npipe / 500，或日志出现 no route to host，说明 Docker 引擎掉线。
   先退出所有 P2M Desktop 窗口，再重启 Docker Desktop；等 docker ps 正常后再打开桌面端。
   本次已把视频 Range 请求从普通 API 限流/缓冲里拆出来，避免拖动进度条时被 429 或缓冲卡住。
4. 视频暂停时点击画面无反应：1.0.0 修复版已把点击区域扩大到整个播放器，并给暂停遮罩加了真实播放按钮；
   若浏览器仍拦截自动播放，左上角会给出“请点播放按钮继续”的提示，不再静默失败。
5. 重复双击桌面图标会打开多个实例、内存翻倍：修复版已加单实例锁，第二次启动只会把已有窗口拉到前台。
6. 从视频页切回工作台特别慢：keep-alive 会保留视频页，修复版在离开 /video 路由时自动暂停 video，
   不再让视频在隐藏页面里继续解码。实测切回工作台约 34ms。
7. 装到别的局域网电脑：安装包本身不需要 Node/Docker，只要能访问 192.168.3.247:12302 即可。
8. 卸载：Windows 设置 -> 应用 -> P2M Desktop。

六、1.0.1 刷新与断网白屏修复
- 刷新快捷键：F5 重新加载，Ctrl+R 重新加载，Ctrl+Shift+R 强制重新加载（忽略缓存）。在线时刷新当前业务页；离线时自动回到本地离线重连页。
- 离线页：显示目标地址、错误码、配置文件路径；桌面端每 3 秒探测一次服务，恢复后自动重新进入业务页；也可点“立即重新连接”。
- 修复白屏根因：
  1) 旧版在 did-fail-load 回调里同步 loadFile(offline.html)，会继承上一次失败导航的 ERR_CONNECTION_REFUSED，离线页实际加载失败；
  2) 旧版 will-navigate 把 file:// 离线页也当外部链接拦截；
  3) 失败导航后 Chromium 还会发 did-finish-load，若此时重置离线状态会跳过离线页。
  新版延迟到失败导航收尾后再加载离线页、允许本地 offline.html 导航，并保留内联兜底页防止极端白屏。
- 前端兜底：路由懒加载 chunk 断网失败时 Vite 触发 vite:preloadError，15 秒冷却内只自动刷新一次；仍失败时由 AppErrorBoundary 显示“页面加载失败 + 重新加载”，不再整页空白。
- 渲染进程异常退出：桌面壳监听 render-process-gone，800ms 后自动重载当前目标或离线页。

七、本次构建校验
- 安装包：P2M-Desktop-1.0.1-x64.exe
- SHA256：E0C693D4D590419691A71D0B8ACB36C3A4BF27FC97F5736A12B2BCA29E1F06B4
- Electron 壳实测：在线 F5 刷新；断网 F5 / 菜单重新加载进入 offline.html；服务恢复自动重连；离线页“立即重新连接”按钮恢复；启动时服务未启动显示离线页后自动重连；打包后的 win-unpacked exe 同样通过。
- 前端构建：npm test 61 文件 / 463 用例通过，npm run build 通过（前端版本 7.6.1）。

八、当前构建说明
当前可执行壳使用 Electron。原因是本机没有 Rust/MSVC 工具链，Tauri 无法直接编译。
前端是 React 19 + Vite（不是 Vue），Header、客户端标识和布局分流代码在 React 侧完成，
后续装好 Rust/MSVC 后可以复用同一套前端逻辑迁移到 Tauri，不需要重写业务代码。

源码位置：
  C:\Users\yeb12\WorkBuddy\Worktrees\SiteYeb\p2u-3-0-langchain-529238b4\desktop-shell
  C:\SiteYeb\frontend\src\lib\clientContext.ts
  C:\SiteYeb\frontend\src\lib\preloadRecovery.ts
  C:\SiteYeb\frontend\src\components\shared\AppErrorBoundary.tsx