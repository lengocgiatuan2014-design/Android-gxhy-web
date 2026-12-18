# 共享货源网页版的本地接口服务：scripts/web_server.py 加 web/ 里的静态页面。只用标准库，所以直接用官方 python 镜像。
# 设备身份（capture/…）和台账（artifacts/live_calls）不进镜像：运行时由上级目录的 compose.yml 挂进来。
FROM python:3.13-slim-bookworm
WORKDIR /app
COPY scripts/ scripts/
COPY web/ web/
USER 1000:1000
EXPOSE 8787
CMD ["python", "-I", "-B", "-X", "utf8", "scripts/web_server.py", "--port", "8787"]
