# B 站收藏夹导出工具

[![测试](https://github.com/realMisakaMikoto/bilibili-favorites-exporter/actions/workflows/ci.yml/badge.svg)](https://github.com/realMisakaMikoto/bilibili-favorites-exporter/actions/workflows/ci.yml)
[![最新版本](https://img.shields.io/github/v/release/realMisakaMikoto/bilibili-favorites-exporter?label=%E6%9C%80%E6%96%B0%E7%89%88%E6%9C%AC)](https://github.com/realMisakaMikoto/bilibili-favorites-exporter/releases/latest)

一个面向 Windows 的本地小工具，用来把哔哩哔哩收藏夹导出为 Excel 或 CSV。支持公开收藏夹，也支持在用户主动导入登录 Cookie 后读取该账号有权访问的私密收藏夹。

## 功能

- 导出标题、作者、发布时间、视频时长、播放量和视频链接。
- 支持 Excel（`.xlsx`）与 CSV（UTF-8 BOM）两种格式。
- Excel 中的发布时间、时长和播放量保持为可排序的数据类型，链接可直接点击。
- 按北京时间（UTC+8）显示发布时间。
- 自动翻页、去重，并保留已失效视频；无法读取详情的条目会生成带链接的占位行。
- Cookie 只在当前程序内存中使用，关闭程序或点击“移除 Cookie”后即不再保留。

## 下载与使用

1. 前往 [Releases](https://github.com/realMisakaMikoto/bilibili-favorites-exporter/releases/latest) 下载 `BilibiliFavoritesExporter-v1.0.0-windows-x64.exe`。
2. 双击运行，将收藏夹链接粘贴到输入框。支持形如 `https://www.bilibili.com/medialist/detail/ml123456789` 的链接，也可直接输入 `ml123456789` 或数字 ID。
3. 选择 Excel 或 CSV，点击“导出收藏夹”，再选择保存位置。

程序为未签名的开源软件，Windows 首次运行时可能显示 SmartScreen 提示。你可以先用 Release 中的 `SHA256SUMS.txt` 校验文件，再选择“更多信息”→“仍要运行”。

## 私密收藏夹与 Cookie

公开收藏夹不需要 Cookie。若要读取私密收藏夹：

1. 在浏览器登录 `bilibili.com`。
2. 使用你信任的 Cookie 管理工具，在 B 站页面导出**未加密**的 Cookie-Editor JSON、Netscape Cookie 文件，或复制 Cookie Header。
3. 在本工具中点击“从文件导入…”或“粘贴 Cookie Header…”。
4. 工具会先通过 B 站官方登录状态接口校验 Cookie；验证成功后再读取收藏夹。

Cookie 相当于账号登录凭证，请勿发送给任何人，也不要上传到 Issue。工具只保留读取收藏夹所需的 `SESSDATA`，以及可选的 `buvid3`、`buvid4`、`DedeUserID`；不会保留写操作使用的 CSRF Token，不会把 Cookie 写入配置、日志或导出文件。导入文件用完后建议立即从磁盘删除。

本工具仅向 `bilibili.com` 的官方 HTTPS 接口发送只读 GET 请求，不会添加、删除或修改收藏夹内容。Cookie 无效、已过期，或当前账号无权访问目标收藏夹时，程序会明确提示。

## 从源码运行

需要 Windows 10/11、Python 3.10 或更高版本，并在安装 Python 时包含 Tkinter 和 `py` 启动器。

```powershell
py -3 -m pip install -r requirements.txt
py -3 app.py
```

也可以安装依赖后双击 `run.cmd`。

运行测试：

```powershell
py -3 -m unittest discover -s tests -v
```

构建 Windows x64 Release：

```powershell
powershell -ExecutionPolicy Bypass -File .\build_release.ps1 -Version 1.0.0
```

构建脚本会创建独立的 `.venv-build` 环境，并在 `dist` 中生成 EXE、ZIP 和 SHA-256 校验文件。

## 数据完整性说明

B 站可能不会向当前账号返回仅 UP 主可见、已删除或无权访问的视频详情。工具会使用收藏夹资源 ID 列表进行完整性核对：能获得 ID 的不可见条目会保留占位行；若核对接口本身失败，完成提示会明确标记为“部分导出”，不会把它悄悄当作完整结果。

## 隐私与免责声明

- 本项目不会主动收集或上传用户数据，也不包含遥测。
- 请仅导出你有权访问的收藏夹，并遵守哔哩哔哩服务条款及当地法律法规。
- 本项目不是哔哩哔哩官方产品；平台接口变更或风控策略可能导致功能暂时不可用。
- 请勿在短时间内频繁请求大量收藏夹，以免触发平台限流。

## 开源许可

源代码采用 [MIT License](LICENSE)。第三方组件许可见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

如遇问题，请在 GitHub Issue 中提供程序版本、错误提示和可公开复现的收藏夹链接；请务必删除 Cookie、UID 等敏感信息。
