# Android 共享货源 Web 服务

服务器应用目录的脱敏快照（2026-12-18），不是 Android 原生源码或完整生产环境备份。包含 Python 服务、网页、OpenAPI 文件、API 文档页面、Dockerfile 和离线示例数据。

## 与部署版本的差异

- 加密参数从进程环境读取，仓库不保存实际值。`GXHY_ECB_KEY_HEX`、`GXHY_CBC_PASS_HEX`、`GXHY_CBC_SALT_HEX`、`GXHY_CBC_IV_HEX` 均为原始字节的十六进制表示。通过私有配置注入，不要提交到 Git 或写进镜像。服务端的示例 IP 已换成文档地址。
- 不包含线上 Compose 配置、设备身份、会话、抓包、使用台账、SSH 密钥或日志。现有程序在离线模式也依赖私有配置和本地样本进行身份初始化和数据自检；仅克隆仓库不能独立启动完整服务。
- Dockerfile 只负责构建应用镜像；默认端口 8787，默认仅监听回环地址。不要将无鉴权服务直接暴露到公网。

## 构建与文档

```sh
docker build -t android-gxhy-web:local .
```

直接查看 `web/docs/live.txt`、`web/docs/offline.txt` 和 `web/openapi*.json`。配置齐全并启动服务后，API 参考页位于 `/docs`。`web/fixtures/data.json` 为合成示例，不是线上数据。
