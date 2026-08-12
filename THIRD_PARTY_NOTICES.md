# 第三方组件许可说明

本项目的源代码采用 MIT License。Windows 可执行文件还包含以下第三方组件：

| 组件 | 用途 | 许可证 |
| --- | --- | --- |
| Python | 程序运行时 | Python Software Foundation License |
| Tcl/Tk | 桌面图形界面 | Tcl/Tk License（BSD 风格） |
| openpyxl | 生成 Excel 文件 | MIT License |
| et_xmlfile | openpyxl 的 XML 写入依赖 | MIT License |
| PyInstaller bootloader | Windows 可执行文件引导程序 | GPL-2.0-or-later，附带 Bootloader Exception |

各组件的完整许可证文本与源码可从其官方项目获取：

- Python：https://www.python.org/
- Tcl/Tk：https://www.tcl.tk/
- openpyxl：https://foss.heptapod.net/openpyxl/openpyxl
- et_xmlfile：https://foss.heptapod.net/openpyxl/et_xmlfile
- PyInstaller：https://pyinstaller.org/

PyInstaller 仅用于构建发布文件，其 Bootloader Exception 允许将生成的可执行文件按本项目的许可证分发。Windows Release 压缩包中的 `THIRD_PARTY_LICENSES.txt` 收录了随可执行文件分发的完整第三方许可证文本。
