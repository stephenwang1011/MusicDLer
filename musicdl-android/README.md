# MusicDLer Android

独立的 Kotlin + Jetpack Compose 安卓工程。Windows 工程、Python 运行时、桌面设置与打包脚本均不依赖此目录。

## 当前功能

- Android 10 / API 29 及以上；原生界面，跟随系统深浅主题。
- 网易云、QQ、咪咕、酷我、千千的元数据搜索。每页 10 首，最多 5 页，按需请求并缓存当前搜索的已访问页面。
- 每次切换音源默认选择无损；音质菜单按音源区分，仅显示不低于 128 kbps 的档位，安卓菜单不显示 kbps 数字。
- 网易云另支持高清臻音（jyeffect）与超清母带（jymaster），不可用时依次降到 Hi-Res、无损等档位。新档位要求接口明确确认档位，并通过实际高解析无损文件校验；下载记录显示实际位深与采样率。
- 从所选档位逐级向下尝试，不自动升级。下载后检查实际格式、码率、位深、采样率和时长，拒绝试听片段及伪无损；当前档位的文件不合格时，先继续尝试同档其他接口，再降级。
- 搜索与下载相互独立；最多同时处理 10 首歌曲，包含解析、传输、标签和保存阶段。超限批次整体拒绝，弹窗提示；进行中的同源同歌去重。
- 每个下载任务保存请求音质、校验通过的实际音质和目录快照。降级会明确标注，重试仍从原先请求的档位开始。单个停止、停止全部、失败重试、历史清理与打开音频。
- 默认保存到系统 `Download/MusicDL/`，也可通过系统目录选择器授权自选目录。
- 文件名为 `歌曲名称-歌手姓名.扩展名`，同名追加 `(2)`，避免覆盖；同时保存 `.lrc`。
- 搜索结果每首歌带有试听按钮，按当前选择的音质解析并播放。播放中再次点击会停止，开始另一首或切换音质会停止上一首。
- 音源提供中文翻译时，英文原文和中文翻译会使用相同时间戳保存为相邻两行。
- MP3、FLAC、M4A、OGG 标签：标题、艺术家、专辑、年份、内嵌歌词、封面。音源缺少的信息显示在完成记录中。
- 前台服务及通知栏展示后台下载；任务保存到 SQLite。进程退出后未完成任务标记为中断，由用户重试时重新解析地址。

## 架构

`Models.kt` 定义平台、音质、歌曲与任务模型；`Providers.kt` 适配接口；`Network.kt` 提供可取消 HTTP 与流式传输；`Downloads.kt` 管理任务和前台服务；`AudioFiles.kt` 校验、标签与 MediaStore/SAF 发布；`Design.kt` 定义设计令牌与轻量微晶材质；`MainActivity.kt` 承载界面及搜索状态。

UI 参考 `D:/young/work/leapauto/design/零跑智控-设计规范.md` 的中性配色、双主题、渐变材质与高对比弹窗；未引入实时高斯模糊库。

## 构建

需要 JDK 17、Android SDK Platform 35、可访问 Maven 仓库的网络。设置 `JAVA_HOME` 和 `ANDROID_HOME`。

```powershell
cd D:\young\work\hack\musicdl-android
.\build.ps1
```

产物：`dist/MusicDLer-Android-1.0.0.apk` 与 SHA-256 校验文件。首次运行生成本地发布签名，密钥及配置均在 `.gitignore` 内；请单独妥善保管 `release-signing.jks` 和 `signing.properties`，后续升级必须复用，不能交给公开源码包。

`-SkipChecks` 仅用于当前代码已有通过的检查结果时复用；`-LiveChecks` 额外执行真实音源检查。普通构建测试不依赖音源在线。

Windows ZIP 和 Android APK 同时构建：

```powershell
cd D:\young\work\hack
.\build-musicdl.ps1
```

两个子构建保持独立，版本号各自管理；汇总到 `musicdl-releases/`。可用 `-SkipWindows` 或 `-SkipAndroid` 单独构建。

## 验证

```powershell
.\gradlew.bat :app:testDebugUnitTest :app:lintRelease
.\gradlew.bat :app:testDebugUnitTest -PliveMusic
.\gradlew.bat :app:connectedDebugAndroidTest
```

实机测试包含四种音频格式标签往返、MediaStore 同名文件与歌词、十任务并发及超限拒绝、取消、向下回退与发布、深浅色界面。测试音频是本地合成的三秒正弦波及 24-bit / 96 kHz 静音，不包含商业歌曲；可用 `tools/generate-test-audio.ps1 -Ffmpeg <ffmpeg路径>` 重建。

真实接口随平台授权、地区、网络、版权与第三方服务状态变化；接口搜索成功不代表每首歌都有可下载的完整资源。没有完整资源时明确失败，不以试听文件冒充成功。后台服务也受 Android 的时间额度、厂商节电和用户强制停止限制。

开发测试 APK 使用开发签名；发布 APK 使用独立的本地发布签名。两者签名不同，不能直接互相覆盖；本轮手机上验证的是开发测试版，同一代码的发布产物另行提供。

当前测试手机需保留数据直接覆盖时，执行 `.\build.ps1 -UseTestCertificate`。它同样执行 Release 代码与资源裁剪、关闭调试，但沿用开发测试证书，输出 `MusicDLer-Android-1.0.0-device-release.apk`。这是本地设备兼容包，不是用于公开发布的独立签名。

## 许可

音源协议参考 CharlesPikachu/musicdl 2.14.2（PolyForm Noncommercial 1.0.0）。本地个人非商业构建；公开分发前需核对上游打包分发条件。音频标签库使用 Adonai/jaudiotagger 2.3.14（LGPL）；其他依赖见 `THIRD-PARTY-NOTICES.md` 与应用内开源许可。
