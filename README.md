# E-ink 网页抓图工具

轻量级网页抓图工具，专为16级灰度墨水屏优化。支持NAS/PC/服务器部署，零外部依赖。

## 特性

- 轻量架构：单Python进程，零外部中间件
- 灰度优化：支持2/4/8/16级灰度量化
- URL参数：通过URL自定义分辨率、灰度级别等
- 本地缓存：基于文件系统的缓存，24小时过期
- 安全防护：SSRF防护、内网地址过滤
- Web界面：可视化配置参数、预览结果
- 多场景部署：NAS/PC/服务器/GitHub Actions

## 快速开始

### 1. 安装依赖

```bash
pip install -r requirements.txt
playwright install chromium
```

### 2. 启动服务

**Windows 用户（推荐）：**

双击 `start_service.bat` 即可启动服务。

**命令行启动：**

```bash
python app.py
```

访问 http://localhost:5000

### 3. API调用

```bash
# 默认参数
curl "http://localhost:5000/api/screenshot?url=https://example.com"

# 自定义参数
curl "http://localhost:5000/api/screenshot?url=https://example.com&width=800&height=600&grayscale=4"

# 直接下载图片
curl -o screenshot.png "http://localhost:5000/api/screenshot?url=https://example.com&download=true"
```

## Docker部署

```bash
docker build -t eink-screenshot .
docker run -p 5000:5000 eink-screenshot
```

## 参数说明

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| url | string | 是 | - | 目标网页URL |
| width | int | 否 | 1024 | 输出宽度(100-4096) |
| height | int | 否 | 758 | 输出高度(100-4096) |
| grayscale | int | 否 | 16 | 灰度级别(2/4/8/16) |
| mode | string | 否 | viewport | 截图模式 |
| format | string | 否 | png | 输出格式(png/jpg) |
| quality | int | 否 | 85 | JPG质量(1-100) |
| download | bool | 否 | false | 直接返回图片 |

## 截图模式

- **viewport**: 按指定宽高截取视口
- **full**: 宽度固定，高度自适应整页
- **element**: 截取指定元素
- **page**: 按高度分页，输出多张图

## 系统要求

- Python 3.8+
- 内存: 512MB+
- 磁盘: 1GB+

## 项目结构

```
eink-screenshot/
├── app.py                # 主程序
├── requirements.txt      # Python依赖
├── Dockerfile            # Docker配置
├── start_service.bat     # Windows 启动脚本
├── stop_service.bat      # Windows 停止脚本
├── restart_service.bat   # Windows 重启脚本
├── templates/
│   └── index.html        # Web前端页面
├── screenshots/          # 截图输出目录
└── cache/                # 缓存目录
```

## Windows 服务管理

项目提供了三个批处理脚本，方便 Windows 用户管理服务：

| 脚本 | 功能 | 使用场景 |
|------|------|----------|
| `start_service.bat` | 启动服务 | 日常启动、开机后手动启动 |
| `stop_service.bat` | 停止服务 | 需要释放端口、更新代码前、临时关闭服务 |
| `restart_service.bat` | 重启服务 | 修改配置后生效、服务异常需要恢复、更新代码后重新加载 |

### 开机自启动

首次部署时，可通过以下命令注册开机自启动（需管理员权限）：

```cmd
schtasks /create /tn "EinkScreenshot" /tr "d:\WEB2PNG\eink-screenshot\start_service.bat" /sc onstart /ru Administrator /rl highest /f
```

如需取消自启动：

```cmd
schtasks /delete /tn "EinkScreenshot" /f
```
