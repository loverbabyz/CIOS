---
title: 家庭网页登录为什么返回 403
subtitle: CIOS 本机版 · 2026-12-08
theme: blueprint
template: doc
lang: zh
---

本机审计显示，14:28:14 和 14:28:16 的两次登录都停在 Django 的 CSRF 检查。密码验证尚未执行。原始审计记录没有保存浏览器类型和请求头，下面的请求头来自独立合成实例的对照实验。

## 在系统 WebKit 中复现

| 普通表单提交 | CSRF Cookie 与请求令牌 | 服务端收到的 Origin | 正确密码的结果 |
|---|---|---|---|
| 旧版网页 | 都存在 | `null` | 403 |
| 修复版网页 | 都存在 | 当前本机网页的来源 | 200 |

网页原先为文档设置 `no-referrer`。旧版登录请求继承了这项策略。在实测的系统 WebKit 中，提交时的来源被序列化为 `null`，Django 无法将它与当前站点匹配。详情见 [Fetch 标准的 Origin 请求头算法](https://fetch.spec.whatwg.org/#append-a-request-origin-header)。

## 修复后的登录流程

```flow
用户点击登录 -> 读取当前会话的 CSRF 令牌
读取当前会话的 CSRF 令牌 -> 向同源地址提交
向同源地址提交 -> Django 核对来源和令牌
Django 核对来源和令牌 -> 验证用户名和密码
```

现在只有本机 API 的 POST 显式使用 `same-origin` 来源策略。Django 继续验证来源、Cookie 和令牌。网页每次提交登录时重新领取令牌。在 Chrome 复验中，错误密码返回 401；更换测试 Cookie 后重新输入正确密码，返回 200。

## 如何使用与复验

打开「启动家庭网页版.command」当次显示的地址，用原有账户登录。重新加载页面即可获取当前实例下发的脚本。若仍提示登录安全校验失败，请核对浏览器地址和该站点的 Cookie 设置。

项目的 Chrome 登录专项回归为 `node tests/browser_family.cjs --login-only`，环境要求见 README。测试使用新的浏览器个人资料、合成用户和临时数据库，以浏览器原生网络请求完成登录。
