# E-ink 网页抓图工具

轻量级网页抓图工具，专为16级灰度墨水屏优化。支持NAS/PC/服务器部署，零外部依赖。

## 特性

- 轻量架构：单Python进程，零外部中间件
- 灰度优化：支持2/4/8/16级灰度量化，配合多种抖动算法
- 抖动算法：Floyd-Steinberg 误差扩散、Bayer 有序抖动、无抖动
- 自定义文件名：支持域名命名（如 `qqcombody.png`）、时间戳命名（如 `143052123.png`）
- URL参数：通过URL自定义分辨率、灰度级别、抖动算法等
- 本地缓存：基于文件系统的缓存，24小时过期，支持强制刷新
- 安全防护：SSRF防护、内网地址过滤
- Web界面：可视化配置参数、预览结果、内置帮助页面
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

访问 http://localhost:8964

### 3. API调用

```bash
# 默认参数（域名命名文件名）
curl "http://localhost:8964/api/screenshot?url=https://example.com&filename=domain"

# 自定义分辨率和灰度
curl "http://localhost:8964/api/screenshot?url=https://example.com&width=800&height=600&grayscale=4"

# 使用 Bayer 有序抖动（推荐 E-ink）
curl "http://localhost:8964/api/screenshot?url=https://example.com&dither=ordered"

# 时间戳文件名
curl "http://localhost:8964/api/screenshot?url=https://example.com&filename=time"

# 直接下载图片
curl -o screenshot.png "http://localhost:8964/api/screenshot?url=https://example.com&download=true"

# 强制重新截图（不读取缓存，适合日历等即时信息）
curl "http://localhost:8964/api/screenshot?url=https://example.com&no_cache=true"

# 截取指定元素
curl "http://localhost:8964/api/screenshot?url=https://example.com&mode=element&selector=h1"
```

## Docker部署

```bash
docker build -t eink-screenshot .
docker run -p 8964:8964 eink-screenshot
```

## 参数说明

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| url | string | 是 | - | 目标网页URL |
| width | int | 否 | 1024 | 输出宽度(100-4096) |
| height | int | 否 | 758 | 输出高度(100-4096) |
| grayscale | int | 否 | 16 | 灰度级别(2/4/8/16) |
| dither | string | 否 | none | 抖动算法(none/fs/ordered) |
| mode | string | 否 | viewport | 截图模式 |
| selector | string | 否 | - | CSS选择器（mode=element时生效） |
| format | string | 否 | png | 输出格式(png/jpg) |
| quality | int | 否 | 85 | JPG质量(1-100) |
| filename | string | 否 | auto | 文件名规则(auto/time/domain) |
| download | bool | 否 | false | 直接返回图片 |
| no_cache | bool | 否 | false | 强制重新截图，不使用缓存 |

## 文件名规则

| 模式 | 参数值 | 示例 | 说明 |
|------|--------|------|------|
| 默认Hash | `auto` | `a1b2c3d4.png` | 基于参数生成MD5哈希 |
| 域名命名 | `domain` | `qqcombody.png` | 域名+截图模式，同名覆盖 |
| 时间戳 | `time` | `143052123.png` | 时分秒毫秒（HHmmssSSS） |

**域名命名规则详解：**
- 从URL提取域名，去掉 `www.` 和所有 `.`（如 `www.qq.com` → `qqcom`）
- 拼接截图模式：viewport → `body`，full → `full`，element → CSS选择器名
- 示例：`https://news.ycombinator.com` 视口截图 → `newsycombinatorbody.png`
- 示例：`https://qq.com` 元素截图 `#header` → `qqcomheader.png`
- 同名文件自动覆盖

## 抖动算法

| 算法 | 参数值 | 特点 | 推荐场景 |
|------|--------|------|----------|
| 无抖动 | `none` | 色阶断层明显，文件最小 | 纯文字页面 |
| Bayer有序 | `ordered` | 规律点阵，无颗粒噪声 | **E-ink 首选**，图文混合 |
| Floyd-Steinberg | `fs` | 细节丰富，有颗粒感 | 照片类内容 |

## 截图模式

- **viewport**: 按指定宽高截取视口
- **full**: 宽度固定，高度自适应整页
- **element**: 截取指定元素（需配合 `selector` 参数）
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
├── config.json           # 用户配置
├── start_service.bat     # Windows 启动脚本
├── stop_service.bat      # Windows 停止脚本
├── restart_service.bat   # Windows 重启脚本
├── templates/
│   └── index.html        # Web前端页面（含帮助页面）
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

## 配置说明

编辑 `config.json` 可修改默认参数：

```json
{
    "port": 8964,
    "host": "0.0.0.0",
    "screenshot_timeout": 30,
    "max_cache_size_gb": 5,
    "max_image_size_mb": 10,
    "default_width": 1024,
    "default_height": 758,
    "default_grayscale": 16
}
```
