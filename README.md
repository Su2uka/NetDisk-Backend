# AeroDrive · FastAPI 服务

Qt 客户端默认连接 `http://127.0.0.1:8000/api/v1`。FastAPI 在宿主机运行，Compose 提供 MySQL、Redis 和 MinIO。文件内容保存在对象存储中，数据库记录目录、元数据和账号，Redis 保存刷新令牌与注册验证码。

## 首次运行

在本目录下使用 Python 3.11 或以上版本、uv 和支持 `--wait` 的 Docker Compose。以下命令适用于全新环境。已有数据库请先阅读下方升级说明。

```sh
uv sync --frozen
python scripts/init_env.py
docker compose up -d --wait
uv run --frozen python -m scripts.create_user alice@example.com
uv run --frozen uvicorn main:app --host 127.0.0.1 --port 8000
```

初始化命令为数据库、JWT 和 MinIO 分别生成随机密钥，已有 `.env` 时会退出。新环境使用独立的 Compose 项目名 `aerodrive-local`。同机有多个副本时，请为每个副本分配唯一的 `COMPOSE_PROJECT_NAME` 并避免占用相同端口。已有环境升级时保留原项目名。账号命令提示输入并确认密码，在当前数据库创建普通用户，已有账号保持原样。启动服务后即可用该账号登录。

在另一个终端检查 `http://127.0.0.1:8000/health/ready`。响应中的 `database`、`redis` 和 `storage` 均为 `true` 时可以开始传输。浏览器访问 [接口文档](http://127.0.0.1:8000/docs)，使用邮箱填写 OAuth2 的 `username` 字段。

桌面端自助注册需要在 `.env` 中设置 `RESEND_API_KEY` 和已验证发件人 `EMAIL_FROM`，然后重启 FastAPI。未配置密钥时不会发送或保存新验证码。已创建账号可正常登录。

## 运行配置

| 配置项 | 使用方式 |
| --- | --- |
| `MYSQL_DATABASE`、`MYSQL_USER`、`MYSQL_PASSWORD` | 本地 API 和 MySQL 容器共用普通账号。仅 Compose 使用 `MYSQL_ROOT_PASSWORD`。 |
| `DATABASE_URL` | 指向已有数据库时优先使用此连接串，例如 `mysql+aiomysql://user:password@host:3306/netdisk_db`。 |
| `REDIS_URL` | 默认使用本机 6379 端口。刷新令牌使用原子操作 `GETDEL`，要求 Redis 6.2 或以上。 |
| `MINIO_ENDPOINT`、`MINIO_SECURE` | 地址使用 `host:port`，HTTPS 通过 `MINIO_SECURE=true` 配置。客户端也要能访问这个地址，以便直传或下载。 |
| `MINIO_AUTO_CREATE_BUCKET` | 新生成的开发配置开启此选项，仅在启动时确认桶不存在后创建。旧配置保持关闭，可预先准备 `MINIO_BUCKET`。 |
| `TRASH_AUTO_PURGE_ENABLED` | 默认启动回收站清理任务，立即检查已过期记录，默认每 60 分钟清理超过 30 天的内容。多进程部署时仅在一个独立进程中开启。 |
| `TRASH_RETENTION_DAYS`、`TRASH_CLEANUP_INTERVAL_MINUTES` | 保留天数及清理间隔均需为正整数。可通过上方开关暂停自动清理。 |

开发 Compose 端口仅绑定回环地址，服务数据沿用 `data/mysql`、`data/redis`、`data/minio`。生产部署请单独配置对象存储服务账号和受保护的数据库、Redis 连接。部署时应确保客户端可访问签名链接中的域名与端口。

## 接口与可观测性

- `GET /health/live` 检查 API 进程。原来的 `GET /` 保留兼容响应。
- `GET /health/ready` 并发检查数据库、Redis 和对象存储桶。某项失败或超时返回 HTTP 503 和对应检查结果。
- `GET /api/v1/workspace/overview` 返回当前用户的文件和目录数量、回收站占用、五类文件统计，以及最近更新和体积最大的文件各至多 10 项。需要请求头 `Authorization: Bearer <access_token>`。
- 参数校验失败保留 HTTP 422、`detail` 和 `errors`，每条错误只返回 `loc`、`type` 与 `msg`，避免回显请求中的密码或文件内容。

## 上传与续传

普通上传和分片初始化都使用 64 位十六进制 SHA-256。服务仅复用当前账号下大小与摘要都匹配的有效文件，回收站内容不参与秒传。普通上传在写入或复用对象前重新计算实际内容的 SHA-256。

新分片会话使用账号目录下的随机 UUID，旧会话按数据库记录的对象键续传。每次最多提交 10,000 个分片。完成前服务会分页读取对象存储中的分片，核对序号、ETag 和总字节数，校验失败时保留上传会话。分片直传不会在 API 服务器上重新下载整个文件计算摘要。

## 从原版本升级

1. 备份现有 `.env`、数据库和对象存储，核对回收站保留策略。既有表无需新增字段，启动时 `create_all` 仅创建缺失表。
2. 保留原 `DATABASE_URL`、Redis 地址、桶名和可用密钥。继续使用本地 Compose 时补齐已有 MySQL 的 `MYSQL_USER`、`MYSQL_PASSWORD` 和 `MYSQL_ROOT_PASSWORD`。容器环境变量不会重置已有数据目录的账号密码。先运行 `docker compose config --quiet` 检查配置。
3. `SECRET_KEY` 需为至少 32 个字符的独立随机值，旧模板占位符会被拒绝。更换密钥将使已有 JWT 失效。数据库参数日志默认关闭。
4. 新账号使用 Argon2id，旧 bcrypt 哈希在下次成功登录后自动升级。所有实例应同时支持两种格式，回退前确认旧服务能验证 Argon2id。禁用账号无法再登录、刷新或访问受保护接口。
5. 同一刷新令牌仅可使用一次，客户端应保存刷新响应的新令牌。退出时撤销刷新令牌，已有访问令牌有效至过期。

## 离线回归测试

首次安装开发依赖后即可离线运行。测试使用独立的内存 SQLite 数据库和 ASGI 客户端，隔离邮件、Redis 和对象存储，不读取项目的 `.env`。覆盖登录注册、令牌轮换、文件生命周期、容量变化、工作台统计、就绪检查与启动失败时的资源回收。

```sh
uv sync --frozen
uv run --offline --frozen pytest -q
```

可选的桌面联调由同级 Qt 项目注册到 CTest。构建测试程序后，在客户端目录运行 `ctest --test-dir build -R desktop_api --output-on-failure`。该用例启动独立的本机临时 API，驱动 Qt 完成登录、令牌轮换、检索、文件往返和退出，结束时关闭测试服务。

## 使用真实服务联调

启动 Docker 引擎，使用支持 `!override` 的 Compose。在后端目录执行下面任意一条命令。脚本为每次运行创建独立项目、随机凭据、回环端口和内存临时盘。它不挂载已有的 `data`，结束后移除本次创建的容器和网络。默认不访问邮件服务。

```powershell
uv run --frozen python -m scripts.check_stack
uv run --frozen python -m scripts.check_stack --qt ../NetDisk-Frontend/build/bin/tst_workspace.exe
```

第一条命令检查 FastAPI、MySQL、Redis 和 MinIO，验证普通上传、10 MiB 文件中断续传、秒传、下载摘要和容量统计。第二条命令还会通过 Qt 执行登录、令牌轮换、分页、搜索、普通文件及分片文件往返。运行 Qt 版前先启用 `BUILD_TESTING` 构建客户端，并将相应 Qt 和编译器运行库目录加入 PATH。

仅在需要验证实际邮件服务时追加 `--resend-test-env .env`。这会从指定文件临时读取 `RESEND_API_KEY` 和可选的 `EMAIL_FROM`，通过注册接口发送一封验证码到 [Resend 官方投递模拟地址](https://resend.com/docs/dashboard/emails/send-test-emails)，消耗一次发送额度。脚本使用临时 Redis 中的验证码注册测试账号，核实验证码已删除，并尝试读取该封邮件的状态。仅有发送权限的密钥可能无法获取投递报告。

## 依赖维护

运行依赖维护在 `pyproject.toml`，版本由 `uv.lock` 固定。只部署服务可使用 `uv sync --frozen --no-dev`，或在独立虚拟环境中运行 `python -m pip install -r requirements.txt`。更新依赖时同步导出兼容文件。

```sh
uv lock
uv export --frozen --no-dev --no-hashes --no-emit-project --no-annotate --output-file requirements.txt
```
