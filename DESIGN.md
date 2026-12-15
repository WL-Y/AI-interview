---
name: "Interview OS"
description: "面向中文面试练习的题库、作答与复盘界面。"
colors:
  accent: "#2855db"
  accent-hover: "#163ebd"
  soft: "#edf2ff"
  good: "#087756"
  warn: "#ae3b20"
  ink: "#15213a"
  dim: "#586882"
  line: "#e2e7ef"
  canvas: "#f6f8fc"
  surface: "#ffffff"
typography:
  headline:
    fontFamily: "Inter, -apple-system, BlinkMacSystemFont, \"Segoe UI\", \"PingFang SC\", \"Microsoft YaHei\", sans-serif"
    fontSize: "20px"
    fontWeight: 650
    lineHeight: 1.38
  title:
    fontFamily: "Inter, -apple-system, BlinkMacSystemFont, \"Segoe UI\", \"PingFang SC\", \"Microsoft YaHei\", sans-serif"
    fontSize: "18px"
    fontWeight: 650
    lineHeight: 1.38
  question:
    fontFamily: "Inter, -apple-system, BlinkMacSystemFont, \"Segoe UI\", \"PingFang SC\", \"Microsoft YaHei\", sans-serif"
    fontSize: "16px"
    fontWeight: 600
    lineHeight: 1.55
  body:
    fontFamily: "Inter, -apple-system, BlinkMacSystemFont, \"Segoe UI\", \"PingFang SC\", \"Microsoft YaHei\", sans-serif"
    fontSize: "15px"
    fontWeight: 400
    lineHeight: 1.6
  label:
    fontFamily: "Inter, -apple-system, BlinkMacSystemFont, \"Segoe UI\", \"PingFang SC\", \"Microsoft YaHei\", sans-serif"
    fontSize: "14px"
    fontWeight: 550
    lineHeight: 1.6
  hint:
    fontFamily: "Inter, -apple-system, BlinkMacSystemFont, \"Segoe UI\", \"PingFang SC\", \"Microsoft YaHei\", sans-serif"
    fontSize: "13px"
    fontWeight: 400
    lineHeight: 1.7
rounded:
  filter: "8px"
  field: "9px"
  button: "10px"
  search: "11px"
  editor: "14px"
  panel: "15px"
  dialog: "16px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "12px"
  lg: "16px"
  xl: "20px"
  xxl: "24px"
components:
  button-primary:
    backgroundColor: "{colors.accent}"
    textColor: "{colors.surface}"
    typography: "{typography.label}"
    rounded: "{rounded.button}"
    padding: "0 19px"
  button-primary-hover:
    backgroundColor: "{colors.accent-hover}"
  button-secondary:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    typography: "{typography.label}"
    rounded: "{rounded.button}"
    padding: "0 19px"
  button-plain:
    textColor: "{colors.dim}"
    typography: "{typography.label}"
    rounded: "{rounded.button}"
  button-icon:
    textColor: "{colors.dim}"
    rounded: "{rounded.button}"
    width: "40px"
  search:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
    rounded: "{rounded.search}"
    padding: "0 14px 0 17px"
    height: "50px"
  nav-current:
    textColor: "{colors.accent}"
  filter-selected:
    backgroundColor: "{colors.soft}"
    textColor: "{colors.accent}"
    rounded: "{rounded.filter}"
    padding: "8px 14px"
  review:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.panel}"
    padding: "0 24px"
  editor:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.editor}"
    padding: "14px 16px"
---

# Design System: Interview OS

## Overview

**Creative North Star: "面试工作区"**

Interview OS 用墨蓝题干、灰蓝说明和清晰的留白区分问题、作答与反馈。浏览时，求职者能连续扫读多道题。作答时，面试官的话和自己的回答各有清楚的起点。

品牌图形由五根圆头竖线组成。题库把它延展为一组蓝色声波曲线，线条在靠近文字的一侧淡出。练习和复盘保留小尺寸标志，把大块空间留给对话与原文。

**Key Characteristics:**

- 白底内容区用细线分组，长题干自然换行。
- 实心蓝按钮标出主要操作，浅蓝底表示当前选择。
- 难度、进度和估分均有文字说明。

## Colors

### 主色

钴蓝用于主要操作、当前导航、已收藏的书签和进度条。主要按钮悬停时加深。浅蓝用于选中项和自己的回答，文字保持深色。

### 状态色

松绿表示简历就绪或条件已满足，砖红表示错误。题库另用绿、棕、红搭配“基础”“进阶”“挑战”。岗位图标的底色只帮助区分类别。

**The 状态双提示 Rule.** 难度同时显示文字和高低不同的竖条。即使去掉颜色，仍能辨认级别。

### 中性色

墨蓝承载题干与正文，灰蓝用于辅助操作和说明。白色面板放在冷灰底色上，雾灰线划分内容与工具栏。

## Typography

正文优先使用 Inter，中文按设备回退到苹方或微软雅黑。计时、分数及数量使用等宽数字，数值变化时保持对齐。

- **标题**　阶段标题比面板标题高一级。题库标题在宽屏和手机上分别使用较大和较小字号（34px、26px）。
- **题干**　列表中用半粗体，岗位和主题另起一行。面试官的问题加大字号（17px），放宽行距（1.9），限制行长（43em）。
- **正文与说明**　复盘正文增加行距（1.85），按钮文字略加粗，操作提示和错误沿用说明字阶。

**The 原文保留 Rule.** 问题允许长词换行，回答保留换行和空格，便于对照代码与作答原文。

## Layout

桌面工作区居中，宽度取可视宽度的 92% 和 1160px 中的较小值。复盘页收窄到最多 1100px。图标与文字之间常用小间距，表单分组和面板之间留出更宽的间距。

| 可视宽度 | 空间分配 |
| --- | --- |
| 宽屏 | 题库左侧岗位栏宽 226px。练习和复盘的辅助栏置右，分别宽 290px 和 325px。主栏占剩余空间。 |
| ≤ 980px | 岗位栏缩至 188px，题目行收起末尾箭头。 |
| ≤ 960px | 练习隐藏辅助栏，复盘辅助栏缩至 265px。 |
| ≤ 820px | 岗位改成横向滚动的选择栏，末端保留翻动按钮。 |
| ≤ 720px | 普通页面两侧各留 16px。题库导航换行，题目图标收起。练习对话铺满宽度，输入区留出底部安全距离。复盘改为单栏。 |
| ≤ 545px | 题型单独占一行，难度与随机练习排在下一行。 |

练习区按动态视口高度布局，只有对话记录和进度栏独立滚动。导出复盘时展开逐题详情，隐藏操作按钮，尽量让每道题留在同一页。

## Elevation & Depth

**The 平面分组 Rule.** 同组内容共用一块白底，行间用细线分隔。阴影只用于搜索框、选中的分段控件和对话框。

搜索框用浅蓝阴影从声波背景中分离。分段控件在灰底上托起当前白色选项。弹窗配深蓝半透明遮罩，打开时从下方轻移（14px，240ms）。常规按钮只过渡颜色（160ms）。启用减少动态效果时，动画和过渡缩至近乎即时，滚动恢复为即时定位。

## Shapes

题型筛选、表单字段和按钮使用小圆角。输入区、白色面板与对话框依次放大圆角。自己的回答靠右，上缘右角收紧（2px），其余三角更圆（13px）。阶段序号和实时状态点使用圆形。

## Components

### 按钮与焦点

主按钮为钴蓝底白字，次按钮为白底细边，文字按钮用于辅助操作。常规按钮最小高度为 42px，图标按钮为 40px。键盘焦点使用外扩蓝色描边（3px，偏移 3px），整行题目的描边向内收以免裁切。禁用常规按钮时降低不透明度，配置表单的禁用主按钮单独使用灰蓝底。

### 导航与筛选

顶部导航在当前项下画短蓝线，题型和岗位用浅蓝底与加粗文字标明选中。导航使用 `aria-current`，筛选和收藏使用 `aria-pressed`。收藏后书签由空心变成实心。

### 搜索与作答

搜索框整体显示焦点。桌面空值时提示快捷键 `/`，输入后在原位显示清空按钮。作答框聚焦后边框变蓝，录音转写完成后可校对。回车发送，Shift + 回车换行，中文输入法组词时保留回车给输入法。

### 对话框

原生对话框居中，普通内容宽度为 580px，面试配置为 704px。限制高度（92dvh）并允许内部滚动。空闲时可按 Esc 或点击遮罩退出，忙碌时禁用关闭操作。

### 逐题复盘

用原生折叠控件展示问题、阶段与分数。单题默认展开，完整面试默认折叠。展开后按小标题区分回答、依据和建议，浅灰底引用原话。点击评分依据时，展开相应问题并将焦点移到摘要。

## Do's and Don'ts

- **Do** 用独立按钮处理收藏，保留题干的整行点击区。
- **Do** 让用户能从评分回到对应题目，区分原回答、引用和参考要点。
- **Do** 缩窄屏幕时先收起辅助图标，保留可换行的题干和文字输入。
- **Don't** 不要仅靠绿、棕、红三种颜色区分难度。
- **Don't** 不要把声波铺到作答文字或复盘原文背后。
- **Don't** 不要把演示估分写成已验证的技术结论。
