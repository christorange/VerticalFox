![](assets/header.png)

# VerticalFox

在 Firefox 上拥有自动伸缩垂直标签栏，赋予你的 Firefox 一个干净、极简的外观。同时支持 MacOS、Windows 与 Linux。

![](assets/dark_theme.gif)
![](assets/light_theme.gif)

> [!NOTE]
> 感谢选择我的主题。然而，由于 Firefox CSS selectors 随着 Firefox 更新变得越来越离谱，我将不再积极维护该项目。仍然欢迎大家提 PR 我会及时处理。您也可以在[这里](https://github.com/stars/christorange/lists/firefoxcss)找到很多其他非常优秀的主题。
# 安装指南

1. 根据你所使用的操作系统，下载 release 中的压缩包并解压。（如果你熟悉 Firefox 自定义，你可以直接在源码中找到你要的文件）
2. 在地址栏中输入 `about:config` 并前往，接受风险提示。
3. 搜索 `toolkit.legacyUserProfileCustomizations.stylesheets` 并双击设置为 true。
4. 在地址栏中输入 `about:support` 并前往，在 **应用程序概要** 中找到 **配置文件夹** 并打开。
5. 在打开的目录下新建 `chrome` 文件夹，名称必须全部小写。
6. 复制下载好的 `userChrome.css` 到 `chrome` 文件夹中，重启浏览器。

一切就绪！

