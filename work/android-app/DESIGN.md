---
name: 校园跑助手
description: MuMu 中的原生 Android 单页任务操作界面
colors:
  light-background: "#F8FAF7"
  light-ink: "#16241E"
  light-muted: "#506359"
  light-accent: "#006B4F"
  light-on-accent: "#FFFFFF"
  light-outline: "#D1DCD4"
  light-error: "#BA1A1A"
  dark-background: "#111B16"
  dark-ink: "#E1EAE3"
  dark-muted: "#BCCBC0"
  dark-accent: "#77D9B3"
  dark-on-accent: "#003828"
  dark-outline: "#47564C"
  dark-error: "#FFB4AB"
typography:
  headline:
    fontFamily: "sans"
    fontSize: "26sp"
    fontWeight: 700
  app-title:
    fontFamily: "sans"
    fontSize: "22sp"
    fontWeight: 700
  metric-value:
    fontFamily: "sans"
    fontSize: "24sp"
    fontWeight: 700
  section-title:
    fontFamily: "sans"
    fontSize: "16sp"
    fontWeight: 700
  body:
    fontFamily: "sans"
    fontSize: "16sp"
    fontWeight: 400
  environment:
    fontFamily: "sans"
    fontSize: "15sp"
    fontWeight: 400
  supporting:
    fontFamily: "sans"
    fontSize: "14sp"
    fontWeight: 400
  metric-label:
    fontFamily: "sans"
    fontSize: "12sp"
    fontWeight: 400
rounded:
  action: "20dp"
spacing:
  line-extra: "3dp"
  small: "8dp"
  action-gap: "12dp"
  bottom: "16dp"
  detail-gap: "18dp"
  log-bottom: "20dp"
  gutter: "24dp"
components:
  button-primary-light:
    backgroundColor: "{colors.light-accent}"
    textColor: "{colors.light-on-accent}"
    rounded: "{rounded.action}"
    padding: "0dp 12dp"
    height: "56dp"
  button-secondary-light:
    backgroundColor: "{colors.light-background}"
    textColor: "{colors.light-accent}"
    rounded: "{rounded.action}"
    padding: "0dp 12dp"
    height: "56dp"
  button-primary-dark:
    backgroundColor: "{colors.dark-accent}"
    textColor: "{colors.dark-on-accent}"
    rounded: "{rounded.action}"
    padding: "0dp 12dp"
    height: "56dp"
  button-secondary-dark:
    backgroundColor: "{colors.dark-background}"
    textColor: "{colors.dark-accent}"
    rounded: "{rounded.action}"
    padding: "0dp 12dp"
    height: "56dp"
---

# Design System: 校园跑助手

## Overview

**Creative North Star: "原生任务面板"**

这是对现有实现的描述性名称，不代表另行批准的视觉提案。Operate 使用 Android framework Material 主题与原生控件：状态先行，指标居中，环境及记录随后，底部始终保留两项动作。浅色为略带绿色的纸面，深色为深绿底；绿色情境与简洁的文字层级贯穿同一页面。

没有独立批准的视觉稿。以 `src/local/xbud/runner/MainActivity.java`、`build_app.py` 和 `.impeccable/review/phone-{light,dark,font130,disconnected-transition}.png` 为记录依据。此处只记录 APK 界面；截图与注入状态不证明新流程已完成真实运动。

**Key Characteristics:**

- Android 原生语义、系统文字与系统设置对话框。
- 一个可滚动正文和固定底部操作区。
- 同一绿系语义贯穿浅色、深色与进度反馈。
- 标题、文字说明和按钮名称共同表达状态。

## Colors

### Primary

深绿强调色用于浅色模式的主按钮、次按钮文字和进度前景；薄荷绿承担深色模式的相同角色。主按钮使用对应的 on-accent 文字。具体值以 frontmatter 的 light/dark token 为准。

### Neutral

背景、正文、辅助文字和细线均使用对应主题的 background、ink、muted、outline。状态栏和导航栏跟随页面背景，系统图标随深浅模式切换。这里没有卡片底色层级；代码声明但未应用的 `surface` 不构成界面 token。

### Semantic

error 仅用于 `phase=error` 的主状态标题。普通连接等待仍使用 ink。连接、完成与暂停均有文字提示，不单独依赖颜色。

**The Paired Theme Rule.** 切换主题时一起切换背景、文字、强调色及其前景色，不把浅色按钮文字带到深色按钮上。

## Typography

使用主题声明的 Android `sans`，由系统提供中文回退字体；没有内嵌字体。frontmatter 的单位是 Android sp，尺寸遵从系统字体缩放，不是网页 px。

状态标题最大；应用名次之；三项指标使用独立的粗体数值。分区标题为粗体 body 尺寸。环境文字略小；学校、结果和日志使用 supporting；指标标签使用最小的 metric-label。普通正文为系统正常字重；代码中的粗体使用 `Typeface.BOLD`，没有自定义可变字轴。

所有经 `text()` 创建的文字启用 `tnum`，额外行距使用 line-extra（叠加在系统字体度量上），保留原生字体内边距。按钮文字单独设置为 body 尺寸、关闭强制大写；按钮实际字重和行高仍由原生主题控制。未设置自定义字距或固定行高。

**The Native Type Rule.** 中文与数字都沿用系统字体和 sp 缩放；不把截图像素尺寸当作字体规范。130% 字体截图提供该捕获尺寸下的可读性证据，不构成所有窗口与缩放级别的通过证明。

## Layout

当前 Activity 锁定竖屏。顶层是纵向 LinearLayout：左右 gutter，顶部系统 inset 加 small，底部系统 inset 加 bottom。应用栏固定（56dp），标题按剩余宽度伸展，右侧设置 ImageButton 触控区（48dp）。

正文是占据剩余高度的 ScrollView，启用 fillViewport。顺序固定：学校／验证提示、状态标题、说明、水平进度、三列指标、结果、分隔线、运行环境、运行记录。三项指标等宽，各占一份横向权重；当前没有横向滚动、断点或自动改为纵列的逻辑。

正文节奏来自 small、action-gap、detail-gap、log-bottom、gutter。主说明后留 detail-gap，进度条后留 gutter；指标后留 action-gap，结果后留 gutter。环境与日志分区各以 small 连接标题与正文。分隔线（1dp）与进度视图（5dp）横向占满正文宽度。

底部动作区在 ScrollView 外，上方留 action-gap。两个按钮等宽、固定高度，中间留 action-gap。正文增长时滚动；动作区留在底部。现有截图显示大块正文余白，这是 fillViewport 与固定操作区的自然结果，不需要补装饰内容。

## Elevation & Depth

正文依靠文字层级、留白与单条 outline 分隔线组织，没有自定义卡片、投影或渐变。原生 Button 的默认状态阴影在浅色截图可见；代码未指定 elevation 或 stateListAnimator 数值，因此不将截图推算出的阴影写成 token。设置对话框和开关的层级、焦点与按压反馈由 Android Material 主题提供。

## Shapes

主、次按钮均使用 action 圆角；次按钮额外使用 outline 描边（1dp）。形状由 GradientDrawable 绘制，不是完全胶囊。其余正文无卡片边框；进度条采用系统横向 ProgressBar 形状，不替它声明未设置的圆角。设置图标来自 `android.R.drawable.ic_menu_manage`，不是字体图标。

## Components

### Actions

主按钮实心、次按钮描边。共同使用系统 Button 语义、横向内边距与固定动作高度。RippleDrawable 使用当前 accent 的 RGB、alpha（0x22）；焦点、键盘访问、长按及系统状态动画沿用原生控件，未另设网页 hover 动画。

- `running`、`preparing`、`finishing`、`checking` 时，主按钮 disabled 且 alpha（0.5）；次按钮显示“暂停任务”。
- 其他状态主按钮恢复 enabled 与 alpha（1）。completed 显示“查看小步点”；paused、needs_review 或 `action=open-app` 显示“打开小步点”；其余显示“检查并运行”。
- 失联时恢复主按钮 enabled 与 alpha（1），显示“重新连接”；次按钮恢复“检查环境”，不残留上一个活动状态的“暂停任务”。
- 次按钮在活动状态调用 STOP，在其他状态发起 CHECK；文案和实现动作分别以代码为准，不由视觉预览推导后台结果。

### Status and Progress

主标题是 polite accessibility live region；说明文字承接下一步。水平进度最大值（100），当前值来自状态响应。连接错误将进度置零，并提供运行 Windows 配置程序的说明。轮询周期（2秒），没有自定义过渡时长或骨架屏。

### Metrics and Result

三列固定顺序为里程、平均配速、步频；标签包含单位。里程保留两位小数；状态响应没有 metrics 对象时，三项数值均恢复为破折号。结果另占一行，常规状态展示已过点位／5，完成时展示五点完成及次数变化。它们是文本，不伪装成可点击卡片。

后台加载已保存记录时，以本机日期判断是否为今日完成：今日记录进入 completed；旧日期记录进入 ready，标题为“等待开始今日任务”，说明上次完成日期，进度与点位数归零、metrics 为空。历史合格记录因此不会作为今日完成展示。此行为来自 `bridge_server.py` 的结果加载逻辑，不代表日期切换后的真实运动已得到验证。

### Environment and Logs

环境状态使用两行文字；日志显示最近六条，可选择复制。内容自然换行并随正文滚动，没有独立日志容器或渐变遮罩。

### App Bar and Settings

应用栏显示名称与有“设置”无障碍标签的系统图标按钮。设置使用原生 AlertDialog，内容容器左右 gutter、上下 action-gap；自动运行 Switch 最小高度（56dp），默认开启。对话框有“完成”按钮与后台持续执行／避免重复提交的说明。无新增页面导航、文字输入框、筛选 chip 或底部导航栏。

## Do's and Don'ts

### Do:

- **Do** 使用同一主题的背景、文字和强调色配对。
- **Do** 保留原生控件语义、系统字体缩放和系统 inset。
- **Do** 让主动作的 enabled、alpha 与文案一起随状态恢复。
- **Do** 将增长的说明与记录放在正文滚动区，保留底部动作。
- **Do** 明确区分界面验证状态和真实任务结果。

### Don't:

- **Don't** 从截图臆造阴影数值、断点、动效或未使用的卡片层级。
- **Don't** 用网页 CSS 预览取代 Android 实机的交互和无障碍验证。
- **Don't** 把固定三列与固定按钮高度解释成任意大字体下的适配保证。
- **Don't** 把断连后仍显示的旧指标或日志作为新数据已验证的证据。
