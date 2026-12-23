# MusicDLer

[English](README.md) | 简体中文

音乐搜索与下载工具，包含相互独立的 Windows 桌面版和原生 Android 版。

## 功能

- 网易云、QQ、咪咕、酷我、千千音乐源搜索，每页 10 首，最多 5 页。
- 按音源提供下载音质，默认无损，不可用时自动向下尝试，最低标准 128 kbps。
- 网易云支持 Hi-Res、高清臻音和超清母带，下载后校验实际音频参数与时长。
- 不提供无法解密的加密格式下载选项。
- 搜索与下载独立，最多同时处理 10 首歌曲。
- 搜索结果支持按当前选择的音质试听，播放按钮再次点击停止播放，切换歌曲会自动停止上一首。
- 文件命名为“歌曲名称-歌手姓名”，自动补充可用的音乐标签、歌词和封面。
- 音源提供中文翻译时，英文歌词会在同一时间轴下保存为中英文双行歌词。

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

## GitHub Actions 自动打包

推送到 `main`、推送以 `v` 开头的标签，或在 **Actions → Build Windows and Android → Run workflow** 手动运行，均会分别构建 Windows 和 Android。

Windows 和 Android 分别构建。在该次运行页面的 **Artifacts** 下载 `MusicDLer-Windows-x64-*` 和 `MusicDLer-Android-*`。产物保留 30 天，测试报告保留 7 天。

推送以 `v` 开头的版本标签时，两个平台都构建成功后会自动创建 [GitHub Release](https://github.com/stephenwang1011/MusicDLer/releases)，只上传两个软件附件：**Android APK、Windows 软件 ZIP**。源码直接使用 GitHub 自动提供的 **Source code (zip)**，不再单独打包和上传重复源码。SHA-256 只用于内部校验，不作为 Release 附件。普通 `main` 推送及在分支上手动运行只上传 Actions 产物。Release 附件不受 Actions 产物保留期限制。

```powershell
git tag v1.0.0
git push origin v1.0.0
```

每次新发布使用新标签；重新运行同一标签的构建会更新对应 Release 的附件。整套发布的标签与 Windows、Android 各自的应用版本号独立管理。

需要安卓包保持固定签名、支持后续覆盖升级时，在仓库 **Settings → Secrets and variables → Actions** 配置全部四项：

| Secret | 内容 |
| --- | --- |
| `ANDROID_KEYSTORE_BASE64` | 发布签名密钥文件的 Base64 内容 |
| `ANDROID_STORE_PASSWORD` | 密钥库密码 |
| `ANDROID_KEY_ALIAS` | 签名密钥别名 |
| `ANDROID_KEY_PASSWORD` | 签名密钥密码 |

未配置时，CI 生成测试证书签名的 Release APK，签名可能随运行变化，不能保证覆盖升级。仅配置部分签名项时会明确失败。签名文件不作为产物上传。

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
