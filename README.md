# ClickClickClick 2.0

在 Windows 上用流程图编排桌面操作。把常用动作拖到画布上，录下一组点击，或用中文指令生成步骤。预览计划，确认后再运行。

[下载 Windows x64 便携版](https://github.com/Roicy/clickclickclick/releases/latest) · [流程文件格式](CONTRACT.md)

![ClickClickClick 编辑器，左侧为动作库，中央为循环流程，右侧为步骤属性](docs/editor.png)

## 第一次运行

1. 在 Release 的 Assets 中下载 `ClickClickClick-2.0.0-windows-x64.zip`，解压整个文件夹，双击 `ClickClickClick.exe`。便携版自带运行环境，无需管理员权限。程序没有代码签名。
2. 打开空白记事本，再回到 ClickClickClick。默认示例「每日待办清单」会写一个标题和三行待办。点击「预览」，展开底部执行记录查看步骤。预览不读屏、不移动鼠标、不输入。
3. 点击「运行」并确认，在 3 秒倒计时内切换到刚才的记事本。保持输入焦点在空白文档。**按 F10 急停**，也可点屏幕上方浮条的「停止」。急停不能撤销已经发生的操作。
4. 按 `Ctrl+S` 另存为 `.ccc.json`。编辑器不会自动保存草稿。按 `Ctrl+O` 打开已有流程，按 `F1` 查看操作手册。

## 编排流程

| 用途 | 操作 |
| --- | --- |
| 添加与重排 | 点击动作插入选中步骤之后，或拖到两步之间的连线。可以跨循环和条件分支拖动，支持复制、禁用、撤销和重做。 |
| 鼠标与键盘 | 屏幕取点、单击、双击、右键、定点滚轮、Unicode 文本、按键和组合键。切换窗口后请重新检查焦点。 |
| 录制 | 确认后倒计时，记录左右键点击、滚轮、动作间隔与部分功能键。浮条始终显示。按 **F8** 结束并检查，确认后才添加到画布。按 **F10** 取消并丢弃。 |
| 图像识别 | 框选小块特征明显的图案或导入 PNG。设置匹配阈值，选择找到后点击或只等待。按原始像素匹配，缩放、配色或布局改变后建议重新框选。 |
| 文字识别 | 使用本机 Windows OCR 匹配同一行内的文字，依赖已安装的 OCR 语言和系统 Windows PowerShell。多个命中时取首个。 |
| 流程控制 | 设置等待时长、有限循环、图像或文字条件与两个分支。预览列出两条分支，循环只展示一次。 |
| 调试 | 执行记录显示各步结果。可按需开启失败截图，点击「截图目录」查看。 |

「示例流程」里保留了初版的 **经典双图点击**。将 A、B 替换为目标窗口中的真实图案。默认按顺序分别点击一次，若有需要可放进有限次数的循环。

### 中文生成流程

本地规则解析，无需网络或 API 密钥。用逗号、分号或换行分隔动作，文字内容用双引号包住。循环或条件放在开头，作用到本段结束。复杂嵌套可在画布上进一步编辑。不支持的句子会提示修改。

```text
等待 2 秒，输入“周报”，按下 Ctrl+S
点击 320,480，然后向下滚动 3 格
重复 3 次：输入“完成”；按下回车
如果出现文字“确认”：点击文字“确认”；否则等待 1 秒
```

## 使用边界与隐私

- 适用于 Windows 10/11 x64 普通交互桌面。操作发送到前台窗口，不绑定进程。请在自己有权操作的窗口中使用，留意同名按钮和浮条遮挡。不要用未审阅的流程处理付款、删除等不可逆操作。
- 按键录制限于 Tab、Enter、Esc、F5、Shift+Tab、Ctrl+Tab、Ctrl+Shift+Tab、Ctrl+Home/End/PageUp/PageDown、Alt+方向左/右。不会录入字母、数字或读取剪贴板。需要文本时请手动添加。录制最长 120 秒或 300 步，间隔也计步，不录制拖拽。
- F10 无法注册时拒绝开始运行或录制。录制还需 F8。已保留 F8、F9、F10、F12，部分系统组合键不可作为动作。
- 图像与文字识别在本机进行，OCR 通过内存管道传图。默认关闭失败截图，开启后可能把多屏桌面保存到 `%APPDATA%\ClickClickClick\Failures`。请及时清理。流程文件以明文保存文本、坐标和内嵌图片，分享前先检查敏感信息。
- 物理像素坐标支持负数。每次框选限同一个显示器。超大虚拟桌面可能超过系统 OCR 尺寸上限。图像和文字检测的超时为 0 时只尝试一次，单次系统识别有独立时限。
- 一份流程最多 300 步、嵌套 5 层，每次循环最多 100 轮。单次运行有 10 分钟和 5000 次操作上限，包括重试。详见[文件格式](CONTRACT.md)。

## 本地开发

使用 Windows x64、Python 3.11、Node.js 22.12+ 和 PowerShell 7。前端为 React + TypeScript，Electron 主进程通过私有标准输入输出与 Python 执行器通信。

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
npm ci
npm --prefix web ci
npm run check
npm run build
npm start
```

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe main.py --self-test
npm run test:desktop
npm run package:win
```

Python 测试使用合成图片和隔离的 Windows 消息验证识别、录制与回放。桌面测试会启动独立编辑器，使用临时配置，真实执行步骤只有等待，通过已注册的回调测试急停。打包脚本构建前端和执行器，校验原版模板并将便携包输出到 `release/`。可用 `npm run test:desktop -- "<解压目录>\ClickClickClick.exe"` 复测便携版。

[最初的 Tkinter 版本](https://github.com/Roicy/clickclickclick/tree/35d4c65d9e02511a5a0d25f479cf4028d29415e1) 仍可在提交历史中查看。

