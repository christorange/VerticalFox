![](./assets/header.png)

# VerticalFox
[中文文档](readme_ch.md)

Get an auto-hide vertical tabs experience on Firefox with a clean, compact look. **Works on MacOS, Windows and Linux**.

<p align='center'>
   <img src='./assets/dark_theme.gif' style='max-height:480px;'/>
</p>
<p align='center'>
   <img src='./assets/light_theme.gif' style='max-height:480px;'/>
</p>

> [!NOTE]
> Thank you for choosing my theme. However, due to the more and more annoying and absurd design of Firefox CSS selectors along with Firefox updates, I am no longer actively maintaining this project. PRs are still welcome and I will reponse in time. You can also find some very excellent themes projects [here](https://github.com/stars/christorange/lists/firefoxcss).


## How to apply

1. Download the files in release according to your operation system. You can also directly use the source files you need.
2. If you haven't customized your Firefox before, check out [this guide](https://www.reddit.com/r/firefox/wiki/userchrome/) for how to set up your Firefox and the profiles. TL;DR version:

   1. Navigate to `about:config` in the address bar and accept the risks.
   2. Search for `toolkit.legacyUserProfileCustomizations.stylesheets` and toggle it to true (by double clicking on it).
   3. Navigate to `about:support` in the address bar, under **Application Basics**, find **Profile Folder** and open it. You should now see your profile folder.
   4. Inside your profile folder, create a new folder named `chrome` (all lower case).
3. Once you have your `chrome` folder under your profile directory, copy the `userChrome.css` you downloaded into `chrome`. Alternatively you can create a blank `userChrome.css` and paste the code. Restart your browser.

Now you can enjoy your new Firefox!
