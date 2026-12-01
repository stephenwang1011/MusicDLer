# MusicDLer

[English](README.md) | 简体中文

音乐搜索与下载工具，包含相互独立的 Windows 桌面版和原生 Android 版。

## 功能

- 网易云、QQ、咪咕、酷我、千千音乐源搜索，每页 10 首，最多 5 页。
- 按音源提供下载音质，默认无损，不可用时自动向下尝试，最低标准 128 kbps。
- 网易云支持 Hi-Res、高清臻音和超清母带，下载后校验实际音频参数与时长。
- 不提供无法解密的加密格式下载选项。
- 搜索与下载独立，最多同时处理 10 首歌曲。
- 文件命名为“歌曲名称-歌手姓名”，自动补充可用的音乐标签、歌词和封面。

## 项目结构

| 路径 | 内容 |
| --- | --- |
| `musicdl-windows/` | Python / Tkinter 桌面应用与 PyInstaller 打包脚本 |
| `musicdl-android/` | Kotlin + Jetpack Compose 原生安卓应用 |
| `build-musicdl.ps1` | Windows ZIP 与 Android APK 联合构建入口 |

## Windows 构建

需要 Windows x64 与 Python 3.12。

```powershell
cd musicdl-windows
.\build.ps1 -InstallBuildDependencies -CreateZip
```

产物为 `musicdl-windows/dist/MusicDLer-Windows-x64-Portable-1.5.0.zip`，解压后运行 `MusicDLer.exe`。
更多说明见 [Windows 使用说明](musicdl-windows/README.txt)。

## Android 构建

需要 JDK 17、Android SDK 35，并设置 `JAVA_HOME` 和 `ANDROID_HOME`。

```powershell
cd musicdl-android
.\build.ps1
```

产物为 `musicdl-android/dist/MusicDLer-Android-1.0.0.apk`。
首次构建自动生成本地签名密钥，后续升级需妥善保管并复用密钥。签名文件、密码配置、构建产物、缓存及下载歌曲不提交到仓库。
更多说明见 [Android 项目说明](musicdl-android/README.md)。

联合构建：在仓库根目录执行 `.\build-musicdl.ps1`，产物汇总到 `musicdl-releases/`。

## 测试

```powershell
cd musicdl-windows
python -m unittest -q test_backend test_progress test_tagging test_sources test_quality_options test_fallback test_pagination test_download_tasks
```

```powershell
cd musicdl-android
.\gradlew.bat :app:testDebugUnitTest :app:lintRelease
```

## 上游与许可

音乐源协议参考 [CharlesPikachu/musicdl](https://github.com/CharlesPikachu/musicdl) 2.14.2。
上游使用 PolyForm Noncommercial 1.0.0；其打包分发还需遵守上游附加说明。依赖各自保留原许可，参见两端的第三方许可说明。
音源接口的可用性与歌曲权限会变化，可选音质不代表每首歌都能取得完整资源。
