# v1.0.0 首次发布

这是 B 站收藏夹导出工具的首个公开版本。

## 下载

- `BilibiliFavoritesExporter-v1.0.0-windows-x64.exe`：Windows 10/11 x64 免安装单文件程序。
- `BilibiliFavoritesExporter-v1.0.0-windows-x64.zip`：包含程序、中文说明、MIT 许可证、第三方许可说明与完整许可证文本。
- `SHA256SUMS.txt`：两个发布文件的 SHA-256 校验值。
- `THIRD_PARTY_LICENSES.txt`：随 EXE 分发的第三方组件完整许可证文本。

## 主要功能

- 将收藏夹导出为 Excel 或 CSV，包含标题、作者、发布时间、时长、播放量和视频链接。
- 按北京时间显示发布时间，Excel 中保留可排序的数据类型和可点击链接。
- 自动分页、去重，核对不可见条目，并在结果不完整时明确提示。
- 支持公开收藏夹，以及当前账号有权访问的私密收藏夹。
- 支持 Cookie-Editor JSON、Netscape Cookie 文件和 Cookie Header。

## Cookie 与隐私

Cookie 只在当前程序内存中使用；工具仅保留读取收藏夹所需的少量字段，并通过 B 站官方接口验证登录状态。Cookie 不会写入配置、日志或导出文件，程序也不会修改收藏夹。

## 验证情况

- 19 项单元测试通过。
- Windows x64 EXE 内置 CSV/XLSX 自检通过。
- Windows 11 图形界面启动检查通过。
- 使用公开收藏夹完成真实接口冒烟测试：387 条资源全部进入结果，其中 385 条详情完整、2 条以不可见占位行保留。

## 已知提示

程序未使用商业代码签名证书，Windows SmartScreen 可能在首次运行时显示提醒。请从本页下载，并使用 `SHA256SUMS.txt` 核对文件完整性。B 站接口或风控策略发生变化时，工具可能需要更新。
