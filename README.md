# Function Mouse v1.0.0

多功能鼠标自动化工具，基于 Python + PySide6 + Fluent Widgets 构建。

## 功能模块

### 连点器
- 支持左键、右键、中键点击
- **点击模式**：单击 / 双击 / 按住（停止或暂停时自动松开）
- **点击位置**：当前光标位置 / 固定坐标位置
- 可调点击间隔 1ms ~ 10000ms
- 随机偏移防检测，0 ~ 5000ms
- 点击次数限制或无限点击
- 实时显示：点击次数、每秒点击（CPS）、运行时长

### 识图点击
- 基于 OpenCV 模板匹配
- 可调匹配阈值 0.50 ~ 1.00
- 自动检测间隔 100ms ~ 5000ms
- 支持批量加载模板图片

### 录制回放
- 录制鼠标操作（位置 + 按键 + 时间间隔）
- 回放支持设置重复次数和速度倍率
- 录制内容可保存为 JSON 文件
- 支持加载历史录制文件

### 键盘模拟
- 模拟键盘按键输入
- 支持组合键和文本输入
- 可设置重复次数和按键间隔

### 设置
- 关闭时最小化到托盘
- 开机自启动
- 自动检测更新
- 点击视觉反馈
- 全局快捷键自定义
- 日志行数限制

## 快捷键

| 快捷键 | 功能 |
|--------|------|
| F6 | 开始/继续 |
| F9 | 暂停 |
| F8 | 停止 |

## 安装

```bash
pip install -r requirements.txt
python main.py
```

## 依赖

- Python 3.8+
- PySide6 >= 6.5.0
- PySide6-Fluent-Widgets >= 1.5.0
- pynput >= 1.7.6
- keyboard >= 0.13.5
- Pillow >= 10.0.0
- opencv-python >= 4.8.0

## 项目结构

```
mouse_auto/
├ main.py                 # 程序入口
├ config.json             # 配置文件（运行后自动生成）
├ requirements.txt        # 依赖列表
├ core/
│  ├── clicker.py         # 鼠标点击（单击/双击/按住/固定位置）
│  ├── image_matcher.py   # 识图匹配
│  ├── recorder.py        # 录制回放
│  ├── keyboard_emulator.py  # 键盘模拟
│  └── config.py          # 配置管理
├ gui/
│  ├── main_window.py     # 主窗口
│  ├── clicker_page.py    # 连点器页面
│  ├── matcher_page.py    # 识图点击页面
│  ├── recorder_page.py   # 录制回放页面
│  ├── keyboard_page.py   # 键盘模拟页面
│  ├── settings_page.py   # 设置页面
│  └── theme.py           # Fluent Design 暗色主题
├ assets/
│  └── icons.png          # 应用图标
└ README.md
```

## 许可证

MIT License
