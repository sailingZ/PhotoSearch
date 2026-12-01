# PhotoSearch

在 Windows 上用中文或英文描述画面，搜索自己的本地图片。可以用“手拿产品的特写，玻璃反光”组合多个条件，再按图库目录、色调或 AI 标签筛选。检索和建索引在本机完成。

| 组件 | 用途 |
| --- | --- |
| Jina Embeddings v4 + Qdrant | 图片和查询编码为多向量，通过 MaxSim 对局部画面进行匹配 |
| FiftyOne | 浏览图库、查看原图、打开已保存的搜索结果 |
| Qwen3-VL-8B-Instruct（可选） | 从图片生成中文关键词和风格标签 |

## 从源码安装

准备 Windows 10/11 x64、带 `py` 启动器的 Python 3.11 x64、VC++ x64 运行库，以及能运行 CUDA 12.8 版 PyTorch 的 NVIDIA 驱动。原项目按 12 GB 显存设计。为环境、模型和索引预留至少 30 GB 磁盘空间，可选打标模型另需约 17 GB。

1. 将仓库下载或克隆到可写目录，例如 `D:\PhotoSearch`。
2. 在仓库目录打开 PowerShell，运行以下命令。首次准备会从 PyPI、PyTorch、GitHub 和 Hugging Face 下载运行组件及检索模型。

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\bootstrap.ps1
   ```

3. 准备完成后双击 **安装.cmd** 配置图库路径。双击 **图库管理.cmd**，选择 **1 添加图片并建立索引**。之后新增图片也用这个入口。
4. 双击 **启动.cmd**，在 [搜索页](http://127.0.0.1:5152) 输入描述，在 [图库](http://127.0.0.1:5151) 浏览图片。结束时双击 **停止.cmd**，让数据库正常关闭。

## 数据与模型

你自己选择图片文件夹。图片路径、缩略图、标签、数据库和向量索引随本机使用生成。仓库只提供应用脚本、界面、通用标签词表与配置模板。

模型权重从上游单独获取；使用前请查看 [Jina 模型条款](https://huggingface.co/jinaai/jina-embeddings-v4/blob/main/LICENSE) 和 [Qwen 模型说明](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct)。

日常操作见 [使用说明](使用说明.md)，修改索引、迁移图库或排查数据同步问题前可查阅 [架构说明](ARCHITECTURE.md)。
