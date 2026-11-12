# AndroidAppSizeCompare

对比两个 Android APK / AAB 的体积，交互接近 Android Studio **Analyze APK / Compare with previous APK**。可选把 YooAsset 的 HashName 还原成稳定 BundleName，方便跨版本对齐。

只使用 CPython 标准库（`tkinter`、`zipfile`、`csv`、`struct` 等），**不 pip 安装任何包**。Windows 安装 Python 时需勾选 tcl/tk。

## 环境

| 项 | 值 |
| --- | --- |
| Python | 3.10+，标准库 + tcl/tk（本机验证 3.10.4） |
| Unity | 2022.3.62f3 |
| YooAsset | `com.tuyoogame.yooasset` **3.0.5** |

## 一、比较

### 运行

双击 `AndroidAppSizeCompare.bat`（用 `pythonw` 打开界面并立即退出命令行），或：

```bat
python AndroidAppSizeCompare.py
python AndroidAppSizeCompare.py 旧包.aab 新包.apk
```

旧包、新包可以是 APK、AAB 或 zip，允许混比。路径支持 Windows 资源管理器「复制文件地址」带前后双引号的写法（例如 `"D:\pkg\old.aab"`）。路径行「浏览」旁有「提取」：把当前包解到同级同名目录（如 `game.apk` → `game\`），按 YooAsset 清单还原 BundleName，完成后自动打开该目录。右侧「交换」可对调路径；若已经比较过会自动再比一次。

### 界面

- 目录树展开/折叠，**目录行显示子孙文件大小总和**
- 列：名称（左对齐）、旧大小、新大小、差值（后三列 16 字符宽、右对齐）
- 默认按名称升序，列头显示 ▲ / ▼
- 顶部总结：旧包总大小、新包总大小、净增/减，以及新增（绿）/删除（红）/变大（橙）/变小（蓝）文件数
- 单选切换「原始大小」（`ZipInfo.file_size`）与「压缩大小」（`compress_size`，近似下载大小）
- 「只看差异」隐藏未变文件，祖先目录仍保留；可按状态筛选、按路径搜索
- 导出当前过滤后的扁平 CSV

AAB/APK 按 zip 读条目（与 Studio 打开包体一致）。默认勾选「还原 YooAsset BundleName」：把 `base/assets/yoo/DefaultPackage/{FileName}` 换成稳定 `BundleName`。解析失败则静默退回原始 zip 路径（`base/assets/bin/Data` 等不受影响）。取消勾选则完全按 zip 路径对比。

部分 AAB 以 UTF-8 写入 zip 文件名但未打 UTF-8 标志，工具会还原中文名（例如 `背景光`），避免显示成乱码。

## 二、YooAsset 支持

### 清单格式

对照环境见上文。清单为 `FileMagic=0x594F4F`（`YOO`）、`FileVersion=2`、未加密。

`.report` 只存在于编辑器产物，**不会打进包体**。真正打进 AAB 的是运行时二进制清单：

`base/assets/yoo/DefaultPackage/DefaultPackage_{version}.bytes`

其中已包含每条 Bundle 的 `BundleName`、`FileHash`、`FileSize`、Tags，以及主资源 `AssetPath`。跨版本比体积不需要 `.report`。

磁盘文件名由 YooAsset `BundleFileNaming` 生成：

- `HashName`：`{FileHash}{ext}`，例如 `d377ef566f244dc7acaf81480ade8d2f.bundle`
- `BundleName_HashName`：`{stem}_{FileHash}{ext}`，例如 `defaultpackage_configs_d377ef....bundle`
- `BundleName`：原名（不推荐）

即使统一成 `BundleName_HashName`，hash 一变文件名仍对不上，比较必须还原成 `defaultpackage_configs.bundle` 这类稳定 BundleName。

AAB 里只有 **builtin 首包**实体文件；清单是整包。远程 `update` 包不在 AAB 里，但清单仍有名字和 `FileSize`，整包增量看 CSV/diff，不要以为解包结果就是全部 Bundle。

`BuiltinCatalog.json` 只有 `FileName → BundleGuid(hash)`，**不能**还原 BundleName。

### 命令行

```bat
python yooasset_unpack.py unpack <aab|apk|dir> -o <out>
python yooasset_unpack.py dump <aab|apk|dir> -o <out>
python yooasset_unpack.py diff <old> <new> -o diff.csv
python yooasset_unpack.py diff <old> <new> -o diff.csv --builtin-only
```

- `unpack`：按 BundleName 落盘，并写出 `mapping.json`、`bundles.csv`、`assets.csv`、`unmapped.txt`
- `dump`：只导出清单表，不拷贝实体文件
- `diff`：按 BundleName 对齐两个版本（新增 / 删除 / 哈希变化 / 体积变化）

限制：只识别未加密的 PackageManifest v2；加密或升版会报错。Unity 引擎资源（`base/assets/bin/Data`）不在此映射里。

### 测试

```bat
python tests/test_aab_size_diff.py
python tests/test_yooasset_manifest.py
```

合成 zip 覆盖目录总和、新增删除、中文文件名、HashName 与 BundleName_HashName 还原对齐。若本机存在 Windows Artifacts 或对照 AAB，会额外校验 `.bytes` 与 `.report` 一致，以及跨 FileNameStyle 还原为同一 BundleName。
