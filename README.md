# alphacreate

批次將 PNG 圖檔中的黑色背景利用 Flood Fill 轉換為透明，並輸出至同一資料夾的 Python 工具。

## 功能特色

- **自動 JPG 轉 PNG**：執行流程最一開始會自動將資料夾中所有 `.jpg` / `.jpeg` 圖檔轉存為同名 `.png`（保留原始 JPG 並修正 EXIF 方向），再接著執行去背與後續處理。
- **BFS Flood Fill 去背**：從圖片四邊（或四角）往內擴散移除相連黑色背景，保留主體內部黑色細節。
- **封閉空洞清除（`--fill-holes`）**：自動偵測貼紙外框主色，清除手臂、耳朵等處被外框圍住的封閉黑洞，並透過色偏比對避免誤傷眼白中的瞳孔、頭髮、嘴巴與領帶。
- **邊緣去黑邊柔化（`--defringe`）**：針對透明交界處的反鋸齒像素進行色彩還原（Color Decontamination），消除黑邊並保留平滑半透明邊緣。
- **邊緣內縮（`--erode`）**：去背後沿透明邊界往內收縮指定像素數。
- **LINE 表情貼解析度轉換（`--res180`）**：
  - 一般 PNG 縮放為 `180x180px`（Lanczos 高品質縮放）。
  - 檔名為 `Tab.png`（不分大小寫）時，自動縮放為 `74x74px` 並於左右各補 `11px` 透明邊界成為 `96x74px`。
- **LINE 貼圖解析度轉換（`--res320`，與 `--res180` 互斥）**：
  - 一般 PNG 縮放為 `300x300px`，並於上下左右各補 `10px` 透明邊界成為 `320x320px`。
  - 檔名為 `Tab.png`（不分大小寫）時，產出 `96x74px`（`74x74px`＋左右各 `11px` 透明），並同時利用去背後的 `Tab` 原圖另存 `240x240px` 的 `Main.png`。

## 環境需求與安裝

支援 **macOS**、**Windows** 與 **Linux**，需安裝 **Python 3.9+**（建議 3.10 以上）與 **Git**。

### macOS / Linux

```bash
git clone https://github.com/azun0214/alphacreate.git
cd alphacreate
pip3 install -r requirements.txt
```

### Windows（PowerShell / CMD）

> 安裝 Python 時請記得勾選 **Add Python to PATH**。Windows 環境通常使用 `python`（或 `py`）與 `pip`。

```powershell
git clone https://github.com/azun0214/alphacreate.git
cd alphacreate
pip install -r requirements.txt
```

## 使用方式

### macOS / Linux

```bash
# 基本用法：輸出 <原檔名>_transparent.png 於同一資料夾
python3 black_to_transparent.py /path/to/png_folder

# LINE 表情貼常用組合（清除封閉空洞 + 去黑邊柔化 + 轉 180x180 / Tab.png 96x74）
python3 black_to_transparent.py /path/to/png_folder --fill-holes --defringe --res180

# LINE 貼圖常用組合（轉 320x320(300+10px) / Tab.png 96x74 + Main.png 240x240）
python3 black_to_transparent.py /path/to/png_folder --fill-holes --defringe --res320

# 搭配邊緣內縮 1px 與自訂黑色容許值
python3 black_to_transparent.py /path/to/png_folder --threshold 20 --fill-holes --erode 1 --defringe --res180

# 直接覆蓋原檔並遞迴處理子資料夾
python3 black_to_transparent.py /path/to/png_folder --overwrite -r
```

### Windows（PowerShell / CMD）

> 資料夾路徑若包含空白或中文，請以雙引號 `""` 包起來。

```powershell
# 基本用法：輸出 <原檔名>_transparent.png 於同一資料夾
python black_to_transparent.py "C:\Users\你的名字\Desktop\images"

# LINE 表情貼常用組合（180x180 + Tab.png 96x74）
python black_to_transparent.py "C:\Users\你的名字\Desktop\images" --fill-holes --defringe --res180

# LINE 貼圖常用組合（320x320 + Tab.png 96x74 + Main.png 240x240）
python black_to_transparent.py "C:\Users\你的名字\Desktop\images" --fill-holes --defringe --res320

# 直接覆蓋原檔並遞迴處理子資料夾
python black_to_transparent.py "C:\Users\你的名字\Desktop\images" --overwrite -r
```

## 主要參數

| 參數 | 預設值 | 說明 |
| --- | --- | --- |
| `folder` | `.` | 要批次處理的資料夾路徑 |
| `-t, --threshold` | `15` | 黑色判定容許值（`0`～`255`） |
| `-c, --connectivity` | `4` | Flood Fill 連通方向（`4` 或 `8`） |
| `--seeds` | `corners` | 起始點位置（`corners` 四角［預設，避免底邊衣物黑線被滲入］、`top-sides` 上左右三邊或 `edges` 四邊） |
| `--fill-holes` | 關閉 | 清除被貼紙外框包圍的封閉黑色空洞 |
| `--erode` | `0` | 去背後沿透明交界處往內收縮的像素數 |
| `--defringe` | 關閉 | 啟用邊緣去黑邊柔化（預設寬度 2px） |
| `--defringe-radius` | `2` | 自訂去黑邊柔化寬度（像素） |
| `--res180` | 關閉 | 縮放為 `180x180px`（`Tab.png` 轉為 `96x74px`；不可與 `--res320` 併用） |
| `--res320` | 關閉 | 縮為 `300x300px`＋四周各 `10px` 透明＝`320x320px`（`Tab.png` 轉 `96x74px` 並另存 `240x240px` `Main.png`；不可與 `--res180` 併用） |
| `-s, --suffix` | `_transparent` | 輸出檔名後綴 |
| `--overwrite` | 關閉 | 直接覆蓋原始 PNG |
| `-r, --recursive` | 關閉 | 遞迴處理子資料夾 |
