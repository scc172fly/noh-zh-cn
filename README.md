# NOH 简体中文语言包与单机练习工具

**[打开 HoN 中文资料站](https://scc172fly.github.io/noh-chinese-site/)**

针对 Heroes of Newerth Reborn 0.13.5 的简中翻译、资源包构建脚本，以及 Windows 单机练习启动器源码。

## 构建简体中文语言包

需要 Python 3.12 或更新版本、已安装的 0.13.5 客户端和本地 Noto Sans SC 可变 TrueType 字体。在仓库根目录运行，按自己的安装位置替换路径。

    python -m pip install fonttools==4.69.1
    python build.py --game-archive "C:\Games\Juvio\heroes of newerth\resources0.jz" --font "C:\Windows\Fonts\NotoSansSC-VF.ttf"
    python release/build_package.py release/HoN-Reborn-0.13.5-zh-CN.zip --game-archive "C:\Games\Juvio\heroes of newerth\resources0.jz"

build.py 在仓库根目录生成 resources0.jz。每日公告构建可通过 --motd-zip 传入官方公告存档。生成安装 ZIP 后，按其中的使用说明安装语言包。翻译与审校数据保存在仓库根目录的 TSV 和 JSON 中。

## 单机练习

offline/source/ 保存 Windows 选图启动器源码、英雄名称表及同步脚本。启动器需要单独准备兼容的本地练习运行环境和资源。这个版本的练习工具用于测试英雄和技能。

英雄名称以中文资料站的英雄详情页标题为准。先构建资料站，然后将它的根目录、现有练习语言资源包和输出文件路径交给 offline/source/sync_hero_names.py。同步工具会核对游戏实体名称与练习列表名称，并更新 hero-names.tsv。

[资料站源码与构建说明](https://github.com/scc172fly/noh-chinese-site)

游戏客户端、游戏引擎及地图资源由原权利人保有权利。仓库包含翻译和工具的维护文件。
