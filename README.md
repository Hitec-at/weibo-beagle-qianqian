# 比格钱钱

## 简介

面向微信小程序的只读微博检索项目，专门整理 `@比格钱钱` 的公开微博。列表展示
短摘要和缩略预览，详情展示已收录微博正文与媒体，并可跳转原微博。

微信小程序是唯一正式产品入口。原运维网页及其路由、模板和静态资源已移除，
云托管 `weibo-api` 关闭公网访问，仅响应小程序的私有调用。

## 内容入口

- N宗罪：钱钱真实干过的“坏事”和行为主题。
- i钱创作：大家给钱钱起的爱称、外号，以及围绕这些称呼创作的故事。
- 比格之家：小杨一家的比格式互动。
- 萌钱互动：钱钱与比格犬受害者联盟的互动、关系和 CP 讨论。

## 正事进度

[![项目路线图：收齐旧账、理清罪状、串起故事](docs/roadmap.svg)](docs/roadmap.md)

## 一起整理

发现漏掉的罪证或新故事线，欢迎[提交内容条目](https://github.com/Hitec-at/weibo-beagle-qianqian/issues/new)。请附上原微博链接、对应的 N宗罪，以及一句为什么属于它。

## 文档

- [路线图](docs/roadmap.md)
- [微信小程序迁移与部署](docs/technical/wechat-miniprogram.md)
- [技术文档](docs/technical/README.md)
- [项目语言表](docs/glossary.md)
- [项目决策](docs/decisions/README.md)
- [参与项目](CONTRIBUTING.md)
- [安全说明](SECURITY.md)

## License 与数据

本项目代码使用 [MIT License](LICENSE)。微博正文、评论、图片、视频及其他第三方
内容的权利仍归原作者或相应权利人；MIT License 不覆盖这些内容。项目不再发布
仓库内运营数据快照，生产数据保存在微信云托管 MySQL；历史 `data-*` Release
仅保留为历史记录，不包含抓取 Cookie 或生产 Token。
