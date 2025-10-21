import multiprocessing

# Gunicorn configuration file

# 监听所有网络接口的 8000 端口
bind = "0.0.0.0:8000"

# 设置工作进程数。通常推荐 (2 * CPU核数) + 1
# 这会根据服务器 CPU 动态调整
workers = multiprocessing.cpu_count() * 2 + 1
worker_class = "sync"  # Flask 是同步应用，使用同步工作模式

# 日志记录到标准输出/错误，方便 Docker 管理日志
loglevel = "info"
accesslog = "-"
errorlog = "-"

# 最大请求数，防止内存泄漏，到限后 worker 会优雅重启
max_requests = 1000
