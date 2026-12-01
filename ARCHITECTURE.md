# 架构说明（写给以后要改这套东西的人 / AI）

如果你是被叫来改这个系统的 Claude、Codex 或别的助手，**先读完这一页再动手**。
这里记的都是从代码里看不出来、但踩过就会很痛的东西。

---

## 一句话

本地图片语义搜索：Jina Embeddings v4 把图片和中文/英文查询都编码成
**多向量**，在 Qdrant 上用 **MaxSim（late interaction）** 检索，FiftyOne 负责图库浏览。
全部离线运行，不联网。

## 端口

| 服务 | 地址 | 谁启动 |
| --- | --- | --- |
| FiftyOne 图库 | http://127.0.0.1:5151 | `tools\start-fiftyone.ps1` |
| 检索页面 | http://127.0.0.1:5152 | `tools\start-search-ui.ps1` |
| Qdrant | http://127.0.0.1:6333 | `tools\start-qdrant.ps1` |
| FiftyOne 内置 mongod | 动态端口，运行时发现 | 由 FiftyOne 自己拉起 |

---

## 最重要的一件事：**有两份状态，而且不会自动同步**

| | FiftyOne（mongo） | Qdrant |
| --- | --- | --- |
| 存什么 | 样本、`filepath`、标签、视图 | 每张图约 750 条 128 维向量 + payload |
| 谁写 | `tools\import_images.py` | `fiftyone-v4\scripts\index_images.py` |

**只导入不索引 = 图能看见但永远搜不到，而且没有任何报错。**
这是本系统最常见、也最难 debug 的故障。`tools\health_check.py` 存在的首要目的
就是把这个差集显示出来。

反过来，`tools\relocate_library.py` 必须同时改两边：FiftyOne 的 `filepath` 错了
是网格里图裂开；Qdrant payload 的 `filepath` 错了是**搜索排序仍然正确、但缩略图
全部 404**，因为 `webapp.py` 的 `/thumb` 是照 payload 里的路径去磁盘读图的。

---

## 三个绝对不能踩的坑

### 1. 永远不要 `Stop-Process -Force` 杀 mongod

在本系统的原始机器上，一次批量导入之后强杀 mongod，**3217 个刚导入的样本全部消失**：
数据集文档还在，samples 集合空了。而且 5152 还能正常搜索（向量在 Qdrant，不在
FiftyOne），所以现象看起来像 UI 出问题，不像数据丢失。

正确做法见 `tools\stop_mongod.py`：先 `admin.command("fsync")`，再
`admin.command("shutdown")`。`tools\stop-all.ps1` 已经按正确顺序调用它。

### 2. 永远不要让第二个 mongod 连上同一个 database_dir

`fiftyone-v4\scripts\export_samples.py` 里的 `find_running_mongo_port()` 看起来
过度设计（发现不了端口就直接报错、中文 Windows 的 `netstat` 用 GBK 解码），
原因就是这个：如果它误判成"没有 mongod 在跑"，FiftyOne 就会自己再起一个，
两个进程写同一份数据文件。所有需要连数据库的脚本都必须走这个函数，不要自己写。

这个函数**只认安装目录内的 mongod**（按进程 exe 路径过滤）。别人机器上可能还有
别的 MongoDB（Compass 自带的、别的项目的），连上去只会在陌生的库里找不到
`product-photography`。`health_check.py` 里曾经复制过一份这个函数，然后走岔了 ——
不要复制，`from export_samples import find_running_mongo_port` 就好。

### 3. 同一个 Windows 账户下，只能同时跑一套

实测：把本系统装两份（比如原开发环境 + 这个包），**后启动的那份会连上先启动
的那份的 mongod**，即使两边 `config.json` 的 `database_dir` 完全不同 ——
FiftyOne 的数据库服务是按用户复用的，不校验 `database_dir`。

现象很迷惑：新装的图库里会冒出另一份的数据集。**同事只装一份，不会遇到；
在开发机上再装一份做测试则必然遇到。**

同机测试的绕法：手动启动本安装自己的 mongod 并显式指定 URI。因为上面那个
按路径过滤的发现逻辑，两份可以完全互不干扰：

```powershell
& "<ROOT>\fiftyone\venv\Lib\site-packages\fiftyone\db\bin\mongod.exe" `
    --dbpath "<ROOT>\fiftyone\data\database" --port 3971 --bind_ip 127.0.0.1
$env:FIFTYONE_DATABASE_URI = "mongodb://127.0.0.1:3971"
```

端口冲突同理：改 `tools\paths.py` 和 `tools\paths.psm1` 里的端口常量即可，
它们是唯一的定义处。

### 4. Qdrant 的 point id 是从 FiftyOne 的 sample id 算出来的

```python
# index_images.py
def point_id(sample_id):
    return str(uuid.UUID(hex=str(sample_id).rjust(24, "0").ljust(32, "0")))
```

所以**样本 id 一旦变化，所有向量立刻变成孤儿**。任何"重建数据集"的操作，
如果没有保住原来的 `_id`，就等于把整个索引废掉（要重跑几十分钟到几小时）。
迁移图库位置之所以便宜，正是因为 id 不参与路径。

---

## 路径是怎么解析的

**没有任何脚本写死安装路径。** 全部从 `tools\paths.py` / `tools\paths.psm1` 取，
而这两个文件是从自己所在位置往上一级推出安装根目录的。所以整个文件夹可以
拷到任何盘、任何目录。

搬完之后只需要重新运行一次 `安装.cmd`，因为有 4 类文件确实没法自我定位：

1. 两个 `venv\pyvenv.cfg`（记着创建它们的 Python 路径）
2. `fiftyone\config.json`（数据库、模型目录）
3. `qdrant\config\config.yaml`（存储目录）
4. `library.txt`（图库位置）

想改根目录逻辑，只改 `paths.py` 和 `paths.psm1` 这两处。

### 环境变量是强制覆盖的，不是 setdefault

`paths.apply_v4_env()` 用赋值而不是 `setdefault` 写 `HF_HOME` 等变量。
这是故意的：装过别的 AI 工具的机器上常常有一个全局 `HF_HOME`，继承它会让模型
解析跑到安装目录外面去，表现为"五台机器里坏一台"。

### 也没有任何代理设置

原始版本在 `start-fiftyone.ps1` 里写死了 `HTTP_PROXY=http://127.0.0.1:10808`。
别的机器上没有那个代理，结果是启动卡住而不是明确报错。现在所有脚本都主动
**剥离**继承来的代理变量 —— 本系统只跟 127.0.0.1 说话，模型全离线加载。

---

## 编码：两条相反的规则，都必须遵守

| 文件类型 | 编码 | 为什么 |
| --- | --- | --- |
| `.ps1` / `.psm1` | **UTF-8 带 BOM** | PowerShell 5.1 没有 BOM 就按系统 ANSI（GBK）解码，带中文的脚本会连解析都过不了 |
| `library.txt` 等数据文件 | **UTF-8 不带 BOM** | Python 用 `utf-8` 读会把 BOM 当成路径的第一个字符，导致一个明明存在的目录被判为"不存在" |
| `.cmd` | **纯 ASCII** | cmd.exe 按 OEM 代码页（中文系统是 936）读，UTF-8 中文会变乱码。所有中文提示都放在 PowerShell 脚本里 |

改完带中文的 `.ps1` 记得跑一次仓库里的 `add-bom.ps1`（在构建目录，不在安装包里）。
`paths.py` 读 `library.txt` 用的是 `utf-8-sig`，两种情况都能兼容。

---

## 显存

模型常驻约 8.4 GB、峰值约 9.5 GB。12 GB 显卡是实际下限。

**索引和检索不能同时占用 GPU。** `tools\library-manager.ps1` 在建索引前会自动
停掉检索服务、建完再拉起来，所以正常使用不会撞车。手工跑脚本时要自己注意。

---

## 检索质量：v4 擅长什么、不擅长什么

MaxSim 对每个查询 token 取**全部约 750 个图块里的最大相似度**，所以它看重
**局部证据**，对**全局属性基本无感** —— 一张高饱和的图只要有一小块灰调，
就能满足"低饱和"这个 token。

- **物体、构图、局部细节**（圆柱体、堆叠、手部特写、投影方向）→ 直接搜
- **整体调性**（低饱和、暗调、清新）→ 用 5152 页面上的**数值滑块**筛，
  比在提示词里写可靠得多

那几个数值字段由 `fiftyone-v4\scripts\color_to_qdrant.py` 写进 Qdrant payload，
建库流程会自动跑它。

**饱和度筛选看的是 `sat_p90`，不是 `saturation` 均值。** 这是踩出来的：白底产品图
上摆几个艳色物件，人眼读作"高饱和"，但均值被大片白色拉到地板 —— 一张公认艳丽的
蜡笔图均值 26.5，一张公认素净的海边图 36.5，均值分不开。第 90 百分位问的是
"有没有一块够大的浓彩区域"，同两张图是 134 vs 76，分得很干净。
改这一块之前先想清楚这个区别。

### 三个不进标签、只走数值的维度

饱和度、明暗、色彩丰富度**故意不做成标签**，只做成 5152 页面上的档位筛选。
原因是诚实的绝对切点（`sat_p90 >= 134`）会覆盖 63% 的图库 —— 打成标签就是套话。
而且视觉模型判这类属性会犯和人眼一样的错，还不稳定。**能测的东西不要让模型看。**

---

## AI 标签（可选功能）

`keywords_from_images.py` 用 Qwen3-VL-8B 逐张生成中文关键词，写进 Qdrant payload
的 `keywords`；`keywords_to_fiftyone.py` 再镜像成 FiftyOne 的 `keywords` 字段。
模型走 bitsandbytes NF4 4bit（约 6 GB 显存）—— 这张卡是 Ampere 不支持 FP8，
而 Qwen3-VL-8B 没有 AWQ/GPTQ 仓库，NF4 是唯一可行路径。

**受控词表在 `fiftyone-v4\state\style_vocab.json`，打标 prompt 和 5152 左侧标签栏
读同一份。** 改这个文件两边同时生效。

### 改 prompt 之前必读的两条

**一、留一个骑墙选项，模型就把大半个库塞进去。** 这个坑踩了四次：
特写 40% → 场景化摆拍 53% → 斜角俯视 60% → 高调明亮 55%。每堵掉一个，
它就换一个躲进去。解法不是继续加禁令，是**删掉骑墙项本身**，
以及**只标两端** —— 景别原本必选一档，结果中景 52% + 特写 39% 覆盖了 91% 的库，
现在只标「大特写」和「全景」。

**二、受控词表的词必须豁免 idf 门槛。** `webapp.py` 的关键词匹配有一道特征词门槛
（`SPECIFIC_IDF = 3.0`，只认出现率低于约 5% 的词），用来压掉文件名里的套话。
但词表标签会**合法地**落在 8–9%：`硬光投影` 和 `大特写` 各覆盖约 8.7%，idf 只有
2.5，于是被当成套话滤掉 —— **明明 280 多张图带着标签，搜出来却是 0 张**。
`vocab_grams()` 负责豁免。往词表加词的人必须知道这条。

---

## 关键参数（改之前先想清楚）

- 检索模型 dtype `bfloat16`（**不要**用 4-bit，慢 50–100 倍）。
  这条只针对 Jina v4；打标用的 Qwen3-VL 走 4bit 是对的，两者不冲突
- `max_pixels=602112` → 每张图约 730–780 个 128 维向量
- Qdrant collection `product_photography_jina_v4_mv`，命名向量 `colvec`
- `VectorParams(size=128, distance=Cosine, datatype=float16, on_disk=True,
  multivector_config=MultiVectorConfig(comparator=MAX_SIM))`
- 图片 `encode_image(task="retrieval", return_multivector=True)`
- 文本 `encode_text(task="retrieval", prompt_name="query", return_multivector=True)`
- 向量**不做**池化 / 平均 / 展平

`tools\health_check.py` 会校验 collection 仍然是 `max_sim` 128 维 —— 因为一旦
被误建成单向量，系统不会报错，只是检索质量悄悄变差。

---

## FiftyOne 放大镜（可选，默认没开）

FiftyOne 自带的放大镜可以走本系统的 MaxSim，后端在
`fiftyone\brain_backends\jina_v4_maxsim.py`（一个指向 :5152 的 HTTP 客户端，
不加载模型）。要启用：

```powershell
& "<ROOT>\fiftyone\venv\Scripts\python.exe" "<ROOT>\fiftyone-v4\scripts\register_brain_run.py" --overwrite
```

需要检索服务在跑。**不注册也完全正常** —— 搜索走 5152 页面即可，
本安装包默认就是这个状态。改了后端代码要重启 FiftyOne 才生效。

---

## 这个包里没有的东西

- **图片**：由使用者自己提供，`library.txt` 记位置
- **向量**：由使用者本机建索引产生（约 0.7 秒/张）
- **Jina CLIP v2（旧的单向量方案）**：连同它专用的 torch 一起删掉了，省 6 GB。
  FiftyOne 那个 venv 现在**没有 torch**，实测不影响图库运行；
  别在那个 venv 里 import torch，会失败。跑模型的是 `fiftyone-v4\venv`。
