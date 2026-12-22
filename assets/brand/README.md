# TANKEI · 碳壳 品牌资源包

## 项目命名与文字标识

- 英文项目名为 **TANKEI**，中文名为「碳壳」，中英文并列时写作 **TANKEI · 碳壳**。仓库名、文档、界面和对外展示优先使用全大写，组合名称也保留大写前缀，如 `TANKEI Node`。
- 仅当技术上无法使用大写，或平台的命名惯例不适合大写时，才使用全小写 `tankei`，如域名 `tankei.yunobase.com` 和 Android 包名中的 `tankei`。不要用 `Tankei` 作为项目展示名。
- 文字 Logo 将由项目所有者另行设计并提供。定稿前，名称以普通文本排版，图形标志继续使用现有 TK 母版。

## 设计原则
原始 TK 矢量路径逐字保留，不重新描绘；只调整画布、留白、缩放、底色和设备端辅助边框。TK 图形标志本身为无文字版，纯平面、无强调色。版本标识独立叠加，不写入母版。

- 碳岩灰：`#242424`（原资源名「石墨黑」，色值和文件名不变）
- 暖白：`#F5F3EE`
- Light：暖白背景 / 碳岩灰图形；Dark：碳岩灰背景 / 暖白图形。两种背景色也作为[界面底色](../../docs/design/README.md#全局视觉标准)。

## Alpha 应用图标

所有 TANKEI Alpha 软件的启动图标，都要在右下角加一条从左下向右上倾斜的横幅，文字固定为小写 **`alpha`**。横幅与 TK 图形分层，不能挡住标志。图标经系统裁切或单色化后，五个字母仍须完整可辨。Beta、正式版和应用内品牌标志不带该横幅。

Android 主控使用 [Alpha 自适应图标](../../apps/controller/src/debug/res/mipmap-anydpi/launcher_alpha.xml)和[矢量前景](../../apps/controller/src/debug/res/drawable/launcher_alpha_foreground.xml)。斜幅为 45°，使用明暗主题的交互蓝和镂空文字，普通、圆形及单色图标共用前景。

## 文件目录
| 目录 | 用途 |
|---|---|
| 00-master | 用户确认的原始 SVG，未修改 |
| 01-brand | 方形主标、透明双色版本、自动主题 SVG |
| 02-app | 完整方形 App 图标、圆角展示版、Android 自适应前景/背景 SVG |
| 03-web | 紧凑横向透明标、主题自适应 SVG、16/32/48/64 PNG 及 ICO |
| 04-repository | 仓库及社交头像，方形且增加安全留白 |
| 05-node | 设备端专属细框标识、设备启动/保护界面用小比例标识 |

## 使用建议
- App 商店使用 1024px 不预裁圆角方形 PNG；由平台生成遮罩。圆角版适合展示稿。
- Android adaptive icon：将 foreground/background SVG 转为项目所需的 VectorDrawable 等资源，分别作为前景与背景层；前景已缩小留出遮罩安全区，实际打包时仍须预览设备遮罩。
- Web 控制台：使用 `tankei-web-compact-light.svg` / `tankei-web-compact-dark.svg`，按站点主题切换。若跟随系统主题，可使用 `tankei-web-auto-theme.svg`（CSS prefers-color-scheme，默认浅色）。站内手动切换主题时建议显式切换文件。
- Favicon：可按主题加载两套 SVG 或 ICO；PNG 适合兼容旧环境。
- 设备端：细边框用来区分 TANKEI Node 与主控 App；启动屏版使用更多留白，不包含状态颜色或文字。
- 所有 SVG 均无需外部字体或外链。PNG 为对应 SVG 的栅格导出。

注意：本包是品牌图形资源，不是完整 Android/iOS 工程图标资产目录，也未进行商标相似性检索。
