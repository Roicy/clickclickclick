# ClickClickClick 2.0 流程文件

流程 JSON 为 {version:2, name:string, steps:Step[]}。Step 公共字段 {id:string, type:string, enabled?:boolean, label?:string}。id 为流程内唯一的 1 至 64 字符字符串。流程名最多 80 字。至少一个根步骤，含子步骤最多 300 步，嵌套 5 层。坐标为 Windows 物理像素整数，可负。所有时间字段单位毫秒。可选字段如下，其余必填。

|type|额外字段|
|---|---|
|click|x,y,button?:'left'/'right'/'double' (默认 left)|
|scroll|amount:整数 -20..20，正向上负向下，非 0，x? 和 y? 同时存在则先移到该点|
|text|text:字符串，最多 2000 字|
|hotkey|keys:小写字符串，如 ctrl+s、enter、ctrl+shift+s、tab、f5（f8 f9 f10 f12 保留，ctrl/shift/alt 组合，禁 win 键）|
|wait|ms:整数 0..60000|
|image|image:内嵌 PNG data URL (data:image/png;base64,...)，threshold?:0.5..1 默认 0.85，timeout?:整数 0..60000 默认 5000，action?:click/wait 默认 click|
|ocr|text:目标文字, timeout? 和 action? 同 image|
|if|condition:'image'/'ocr'，image 和 threshold? 或 text 同上，then:Step[], else:Step[]，检测一次不点击|
|repeat|count:整数1..100, steps:Step[]|

## 示例文件

将下方内容以 UTF-8 存成 `example.ccc.json` 后打开。此例仅执行两次等待。

```json
{
  "version": 2,
  "name": "两次等待",
  "steps": [
    {
      "id": "loop", "type": "repeat", "count": 2,
      "steps": [{ "id": "pause", "type": "wait", "ms": 500 }]
    }
  ]
}
```

## 校验和执行

- 不支持的字段或动作、重复编号、越界数值和无效的 PNG 结构会使整个流程校验失败。禁用步骤和条件的两条分支也会校验。
- `enabled` 省略时为真，`label` 最多 80 字。文字检测目标不超过 200 字。PNG 单张最多 8 MiB 和 1600 万像素，解码前的 PNG 文件合计最多 24 MiB。导入流程文件最多 40 MiB。
- 坐标范围为 -100000 到 100000。实际点击位置必须位于已连接的显示器上。匹配到图像或文字时点击区域的中心。超时为 0 时只识别一次。
- 根流程和每个子列表均按数组顺序执行。条件只进行一次检测，按结果执行相应分支。预览会遍历启用的步骤，遇到循环只展开一次，遇到条件则列出两个分支。
- 编辑器与执行器均在本地工作。流程格式没有执行脚本、调用外部命令或按任意路径读取图片的字段。请仍然逐步检查文件中的目标坐标、输入文本和快捷键。
