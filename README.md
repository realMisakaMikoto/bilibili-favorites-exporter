# B 站收藏夹导出工具

[![CI](https://github.com/realMisakaMikoto/bilibili-favorites-exporter/actions/workflows/ci.yml/badge.svg)](https://github.com/realMisakaMikoto/bilibili-favorites-exporter/actions/workflows/ci.yml)

Windows 上的小工具，把哔哩哔哩收藏夹导出成 Excel 或 CSV。公开收藏夹直接导出；私密收藏夹需要先导入登录 Cookie。

## 导出什么

标题、UP 主、发布时间、时长、播放量、视频链接。

Excel 里发布时间、时长和播放量是数值，可以排序，链接能点；CSV 用 UTF-8 BOM。时间按 UTC+8 输出。程序自动翻页并去重，已失效的视频保留成占位行，不静默丢掉。

## 怎么用

1. 到 [Releases](https://github.com/realMisakaMikoto/bilibili-favorites-exporter/releases/latest) 下载 `BilibiliFavoritesExporter-v1.0.0-windows-x64.exe`，双击运行。
2. 粘贴收藏夹链接，例如 `https://www.bilibili.com/medialist/detail/ml123456789`，也可以只填 `ml123456789` 或那串数字 ID。
3. 选择 Excel 或 CSV，点导出，再选保存位置。

EXE 没有代码签名，Windows 首次运行会弹 SmartScreen。可以先用 Release 里的 `SHA256SUMS.txt` 核对哈希，再点「更多信息」→「仍要运行」。

## 私密收藏夹

公开收藏夹不需要 Cookie。读私密收藏夹的步骤：

1. 在浏览器登录 bilibili.com。
2. 用 Cookie 管理工具导出**未加密**的 Cookie-Editor JSON，或 Netscape 格式文件，或直接复制 Cookie 请求头。
3. 在工具里点「从文件导入…」或「粘贴 Cookie Header…」。
4. 程序先调 B 站登录状态接口验证，通过之后才去读收藏夹。

Cookie 只停留在程序内存里，关掉程序或点「移除 Cookie」就没了。程序只保留读取所需的 `SESSDATA`，以及可选的 `buvid3`、`buvid4`、`DedeUserID`；不保留写操作要用的 CSRF Token，不写进配置、日志或导出文件。导入用的文件建议用完就删。

程序只对 bilibili.com 的 HTTPS 接口发只读 GET 请求，不会增删改收藏夹内容。Cookie 过期或账号无权访问目标收藏夹时会直接报错。

## 从源码运行

需要 Windows 10/11、Python 3.10 或更高，安装 Python 时勾上 Tkinter 和 `py` 启动器。

```powershell
py -3 -m pip install -r requirements.txt
py -3 app.py
```

装好依赖后也可以双击 `run.cmd`。

跑测试：

```powershell
py -3 -m unittest discover -s tests -v
```

打包 Windows x64 版本：

```powershell
powershell -ExecutionPolicy Bypass -File .\build_release.ps1 -Version 1.0.0
```

脚本会建一个独立的 `.venv-build` 环境，在 `dist` 里生成 EXE、ZIP 和 SHA-256 校验文件。

## 数据完整性

B 站不一定返回仅 UP 主可见、已删除或无权访问的视频详情。程序会用收藏夹的资源 ID 列表做核对：拿得到 ID 但读不到详情的条目保留成占位行；核对接口本身失败时，完成提示会标成「部分导出」，不当成完整结果。

## 已知限制

- 不是哔哩哔哩官方产品，接口或风控变化可能让功能暂时不可用。
- 短时间大量请求可能触发限流。
- 只导出你有权访问的收藏夹。

## 许可

源码用 [MIT License](LICENSE)，第三方组件见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

提 Issue 请附上程序版本、报错信息和能公开复现的收藏夹链接，并去掉 Cookie、UID 等敏感内容。
