# 使用官方 Python 3.11 瘦身版作为基础镜像，减少镜像体积
FROM python:3.11-slim

# 设置工作目录
WORKDIR /app

# 复制依赖文件并安装（利用 Docker 缓存机制）
COPY requirements.txt requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# 复制所有应用文件
# 假设您的 app.py, gunicorn_config.py, templates/ 都在 Dockerfile 同级目录
COPY app.py .
COPY gunicorn_config.py .
COPY templates/ templates/

# 创建数据目录 (用于存放 utility 缓存文件)
RUN mkdir -p data

# 暴露应用运行的端口
EXPOSE 8000

# 定义容器启动时运行的命令
# 使用 Gunicorn 启动应用，app:app 指向 app.py 模块中的 Flask 实例 'app'
CMD ["gunicorn", "app:app", "-c", "gunicorn_config.py"]