# NetDisk 后端项目迁移说明

这份文档用于把当前后端项目迁移到另一台电脑。项目代码通过 GitHub 同步，运行数据通过本地备份迁移。

当前后端仓库地址：

```text
git@github.com:Su2uka/NetDisk-Backend.git
```

项目中需要分别处理三类内容：

1. 代码：提交到 GitHub。
2. 环境配置：`.env` 单独迁移，不提交到 GitHub。
3. 运行数据：`data/` 目录单独备份，不提交到 GitHub。

## 一、哪些内容会被迁移

### 1. 通过 GitHub 迁移的内容

这些文件和目录应该提交到 GitHub：

```text
api/
core/
models/
repositories/
schemas/
services/
docker-compose.yml
exceptions.py
main.py
requirements.txt
.env.example
MIGRATION.md
```

### 2. 不要提交到 GitHub 的内容

这些内容只属于本机环境，不应该提交：

```text
.env
.venv/
.idea/
.vscode/
__pycache__/
data/
```

其中：

- `.env` 里有真实密钥、数据库连接、API key。
- `.venv/` 是当前电脑的 Python 虚拟环境，新电脑应该重新创建。
- `data/` 是 MySQL、Redis、MinIO 的运行数据，体积可能很大，也不适合放进 Git。

## 二、旧电脑：提交并推送代码

如果代码有新改动，先确认状态：

```powershell
git status
```

提交代码：

```powershell
git add .
git commit -m "Update backend project"
```

推送到 GitHub：

```powershell
git push
```

如果是第一次推送，可以使用：

```powershell
git push -u origin main
```

## 三、旧电脑：备份 .env

`.env` 不会提交到 GitHub，需要单独带到新电脑。

可以直接复制项目根目录下的 `.env` 文件，也可以用加密压缩包或密码管理器保存。

新电脑恢复时，把 `.env` 放回项目根目录即可。

如果不想直接复制旧 `.env`，也可以在新电脑执行：

```powershell
Copy-Item .env.example .env
```

然后手动把 `.env` 里的占位值改成真实值。

## 四、旧电脑：备份 MySQL、Redis、MinIO 数据

这个项目的 Docker 数据都挂载在项目根目录的 `data/` 目录：

```text
data/
  mysql/
  redis/
  minio/
```

对应关系：

| 服务 | 容器名 | 数据目录 |
| --- | --- | --- |
| MySQL | `netdisk_mysql` | `data/mysql/` |
| Redis | `netdisk_redis` | `data/redis/` |
| MinIO | `netdisk_minio` | `data/minio/` |

### 推荐方式：停止容器后备份整个 data 目录

这是当前开发阶段最简单、最适合的方式。

先在旧电脑的项目根目录执行：

```powershell
docker compose down
```

确认容器已经停止：

```powershell
docker compose ps
```

压缩整个 `data/` 目录：

```powershell
Compress-Archive -Path .\data -DestinationPath .\netdisk-data-backup.zip -Force
```

得到的文件：

```text
netdisk-data-backup.zip
```

把这个压缩包拷贝到新电脑，例如放到新电脑项目根目录。

重要：不要在容器运行时直接复制 `data/mysql/`。MySQL 正在写入时强行复制，可能导致数据损坏。一定先执行 `docker compose down`。

### 可选方式：MySQL 单独导出 SQL

如果你只想迁移 MySQL 数据，或者担心直接复制数据目录不够稳，可以额外导出 SQL。

先保证 MySQL 容器正在运行：

```powershell
docker compose up -d db
```

导出数据库：

```powershell
docker exec netdisk_mysql mysqldump -uroot -p1234 --single-transaction --routines --triggers netdisk_db > netdisk_db.sql
```

得到：

```text
netdisk_db.sql
```

之后在新电脑可以导入这个 SQL。

说明：如果已经备份了整个 `data/` 目录，通常不需要再导出 SQL。SQL 方式更适合长期正式备份，`data/` 方式更适合开发机整体迁移。

### MinIO 数据

MinIO 保存的是网盘上传的文件对象。当前项目把 MinIO 数据挂载到：

```text
data/minio/
```

所以备份整个 `data/` 目录时，MinIO 数据会一起迁移。

新电脑恢复后，可以打开 MinIO 控制台检查：

```text
http://127.0.0.1:9001
```

默认账号密码来自 `docker-compose.yml`：

```text
admin
admin1234
```

### Redis 数据

Redis 数据目录是：

```text
data/redis/
```

当前 Redis 启动命令启用了 AOF 持久化：

```yaml
command: redis-server --appendonly yes
```

所以备份整个 `data/` 目录时，Redis 数据也会一起迁移。

如果 Redis 里只是验证码、缓存、临时状态，也可以不迁移 Redis 数据。新电脑启动后 Redis 会重新生成数据。

## 五、新电脑：恢复代码

新电脑需要先安装：

- Git
- Python
- Docker Desktop

克隆后端仓库：

```powershell
git clone git@github.com:Su2uka/NetDisk-Backend.git
cd NetDisk-Backend
```

如果新电脑还没有配置 GitHub SSH key，也可以先用 HTTPS 克隆：

```powershell
git clone https://github.com/Su2uka/NetDisk-Backend.git
cd NetDisk-Backend
```

## 六、新电脑：恢复 Python 环境

创建虚拟环境：

```powershell
python -m venv .venv
```

启用虚拟环境：

```powershell
.\.venv\Scripts\Activate.ps1
```

升级 pip：

```powershell
python -m pip install --upgrade pip
```

安装依赖：

```powershell
pip install -r requirements.txt
```

## 七、新电脑：恢复 .env

如果你已经从旧电脑复制了真实 `.env`，直接放到项目根目录。

如果没有复制真实 `.env`，先创建一份：

```powershell
Copy-Item .env.example .env
```

然后编辑 `.env`，至少确认这些配置正确：

```text
DATABASE_URL
REDIS_URL
SECRET_KEY
RESEND_API_KEY
MINIO_ACCESS_KEY
MINIO_SECRET_KEY
MINIO_ENDPOINT
MINIO_BUCKET
MINIO_SECURE
```

本地开发环境通常可以使用：

```text
DATABASE_URL="mysql+aiomysql://root:1234@127.0.0.1:3306/netdisk_db"
REDIS_URL="redis://127.0.0.1:6379/0"
MINIO_ENDPOINT="127.0.0.1:9000"
MINIO_ACCESS_KEY="admin"
MINIO_SECRET_KEY="admin1234"
MINIO_BUCKET="aerodrive-bucket"
MINIO_SECURE=false
```

## 八、新电脑：恢复 data 数据目录

如果你在旧电脑备份了：

```text
netdisk-data-backup.zip
```

把它放到新电脑项目根目录。

确保新电脑当前还没有启动 Docker 容器。如果已经启动过，先停止：

```powershell
docker compose down
```

解压数据：

```powershell
Expand-Archive -Path .\netdisk-data-backup.zip -DestinationPath . -Force
```

解压后应该能看到：

```text
data/mysql/
data/redis/
data/minio/
```

然后启动容器：

```powershell
docker compose up -d
```

查看容器状态：

```powershell
docker compose ps
```

## 九、新电脑：如果使用 SQL 恢复 MySQL

如果你没有恢复整个 `data/` 目录，而是使用 `netdisk_db.sql`，流程如下。

先启动 MySQL：

```powershell
docker compose up -d db
```

等待 MySQL 启动完成后导入：

```powershell
Get-Content .\netdisk_db.sql | docker exec -i netdisk_mysql mysql -uroot -p1234 netdisk_db
```

导入后可以检查数据库：

```powershell
docker exec -it netdisk_mysql mysql -uroot -p1234 -e "SHOW DATABASES;"
```

如果同时还要迁移 MinIO 文件，需要额外恢复：

```text
data/minio/
```

## 十、新电脑：启动后端

确认 Docker 服务已经启动：

```powershell
docker compose ps
```

启动 FastAPI 后端：

```powershell
uvicorn main:app --reload
```

如果使用虚拟环境中的 Python，也可以执行：

```powershell
.\.venv\Scripts\python.exe -m uvicorn main:app --reload
```

默认访问：

```text
http://127.0.0.1:8000
```

FastAPI 文档一般在：

```text
http://127.0.0.1:8000/docs
```

## 十一、迁移后检查

### 检查 Git 状态

```powershell
git status
```

正常情况下应该看到没有未提交改动。

### 检查 Docker 容器

```powershell
docker compose ps
```

如果容器异常，可以查看日志：

```powershell
docker logs netdisk_mysql --tail 50
docker logs netdisk_redis --tail 50
docker logs netdisk_minio --tail 50
```

### 检查 Redis

```powershell
docker exec -it netdisk_redis redis-cli ping
```

正常返回：

```text
PONG
```

### 检查 MinIO

浏览器打开：

```text
http://127.0.0.1:9001
```

登录后确认 bucket 和文件是否存在。

### 检查 MySQL

```powershell
docker exec -it netdisk_mysql mysql -uroot -p1234 -e "SHOW DATABASES;"
```

确认能看到：

```text
netdisk_db
```

## 十二、常见问题

### 1. 端口被占用

当前服务使用这些端口：

| 服务 | 端口 |
| --- | --- |
| MySQL | `3306` |
| Redis | `6379` |
| MinIO API | `9000` |
| MinIO Console | `9001` |
| FastAPI | `8000` |

如果新电脑已经有 MySQL 或 Redis，可能会端口冲突。可以关闭本机已有服务，或者修改 `docker-compose.yml` 的端口映射。

### 2. 后端连不上 MySQL

优先检查：

1. Docker 容器是否启动。
2. `.env` 中 `DATABASE_URL` 是否正确。
3. MySQL 是否已经初始化完成。
4. `docker-compose.yml` 中的账号密码是否和 `.env` 一致。

### 3. MinIO 上传失败

优先检查：

1. `.env` 中 `MINIO_ENDPOINT` 是否是 `127.0.0.1:9000`。
2. `MINIO_ACCESS_KEY`、`MINIO_SECRET_KEY` 是否和 `docker-compose.yml` 一致。
3. bucket 是否存在。
4. `data/minio/` 是否已经恢复。

### 4. GitHub 推送失败

如果使用 SSH，先测试：

```powershell
ssh -T git@github.com
```

看到类似下面的提示就是成功：

```text
Hi Su2uka! You've successfully authenticated, but GitHub does not provide shell access.
```

然后再推送：

```powershell
git push
```

## 十三、推荐迁移顺序

完整迁移时建议按这个顺序做：

1. 旧电脑提交并推送代码到 GitHub。
2. 旧电脑停止 Docker 容器。
3. 旧电脑压缩 `data/`。
4. 旧电脑复制 `.env` 和 `netdisk-data-backup.zip` 到新电脑。
5. 新电脑克隆 GitHub 仓库。
6. 新电脑创建 `.venv` 并安装 `requirements.txt`。
7. 新电脑放回 `.env`。
8. 新电脑解压 `data/`。
9. 新电脑执行 `docker compose up -d`。
10. 新电脑启动 `uvicorn main:app --reload`。
11. 检查 MySQL、Redis、MinIO 和接口文档。
