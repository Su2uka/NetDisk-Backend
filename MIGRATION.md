# 项目迁移说明

这份说明用于把当前后端项目迁移到另一台电脑，并尽量保证环境可以复现。

## 迁移前准备

1. 确认这些文件会提交到 Git：
   - 项目源码目录：`api/`、`core/`、`models/`、`repositories/`、`schemas/`、`services/`
   - 根目录代码：`main.py`、`exceptions.py`
   - 环境模板：`.env.example`
   - 依赖清单：`requirements.txt`
   - 容器配置：`docker-compose.yml`

2. 不要提交这些本机文件：
   - `.env`
   - `.venv/`
   - `.idea/`
   - `.vscode/`
   - `__pycache__/`
   - `data/`

3. 如果依赖发生变化，在旧电脑重新导出：

   ```powershell
   .\.venv\Scripts\python.exe -m pip freeze > requirements.txt
   ```

4. 如果要保留当前 MySQL、Redis、MinIO 的开发数据，单独备份 `data/` 目录。只迁移代码时可以不备份。

## 推荐迁移方式

1. 在 GitHub、Gitee 或 GitLab 创建一个私有仓库。

2. 在旧电脑提交并推送：

   ```powershell
   git add .
   git commit -m "Prepare project migration"
   git remote add origin <your-private-repo-url>
   git push -u origin main
   ```

   如果当前分支不是 `main`，用下面命令查看：

   ```powershell
   git branch --show-current
   ```

3. 把真实 `.env` 用安全方式单独带到新电脑，例如加密压缩包、密码管理器或可信 U 盘。

## 新电脑恢复

1. 安装基础工具：
   - Git
   - Python
   - Docker Desktop

2. 克隆仓库：

   ```powershell
   git clone <your-private-repo-url>
   cd NetDisk-Backend
   ```

3. 创建并启用虚拟环境：

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

4. 安装依赖：

   ```powershell
   python -m pip install --upgrade pip
   pip install -r requirements.txt
   ```

5. 创建环境配置：

   ```powershell
   Copy-Item .env.example .env
   ```

   然后把 `.env` 中的占位值改成真实值。

6. 启动 MySQL、Redis、MinIO：

   ```powershell
   docker compose up -d
   ```

7. 启动后端：

   ```powershell
   uvicorn main:app --reload
   ```

## 数据恢复

如果旧电脑备份了 `data/` 目录，可以在新电脑首次 `docker compose up -d` 之前放回项目根目录。

如果容器已经启动过，先停止容器：

```powershell
docker compose down
```

再恢复 `data/`，最后重新启动：

```powershell
docker compose up -d
```

## 迁移后检查

运行下面命令确认工作区状态：

```powershell
git status
```

如果后端启动失败，优先检查：
1. `.env` 是否存在且配置正确。
2. Docker 容器是否正常运行。
3. MySQL、Redis、MinIO 端口是否被其他程序占用。
4. `requirements.txt` 是否已经完整安装。
