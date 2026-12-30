# 全國聯合考 PDF 轉 Anki 卡片工具

這個專案可以把放在 `input/` 資料夾裡的全國聯合考 PDF，轉成 Anki 可以匯入的 `.apkg` 牌組 。

產生的卡片形式是：

- 正面：題目圖片
- 背面：題目圖片 + 答案圖片

為避免 `.apkg` 因圖片過大，程式會以 180 DPI、JPEG 品質 90 產生圖片。這在細節與檔案大小間取得平衡，也比無損 PNG 大幅節省容量；若要調整，可修改 `create_anki_deck.py` 開頭的 `IMAGE_DPI` 和 `IMAGE_JPEG_QUALITY`。

不需要會寫程式。照著下面步驟，一行一行複製指令即可。

## 你需要先安裝什麼

### 1. 安裝 Anki

Anki 是用來讀 `.apkg` flashcard 牌組的軟體。

1. 打開瀏覽器。
2. 到 Anki 官方網站：[https://apps.ankiweb.net](https://apps.ankiweb.net)
3. 下載 Windows 版本。
4. 安裝完成後，先不用打開也可以。

如果你的電腦已經有 Anki，可以跳過這一步。

### 2. 安裝 Windows Terminal

Windows Terminal 是比較好用的命令列視窗。你可以把它想成「輸入指令的 App」。

1. 在 Windows 桌面左下角按「開始」。
2. 搜尋 `Microsoft Store`，打開 Microsoft Store。
3. 在 Microsoft Store 搜尋 `Windows Terminal`。
4. 點選 Microsoft 出版的 Windows Terminal。
5. 按「取得」或「安裝」。

如果你的電腦已經有 Windows Terminal，也可以跳過這一步。

### 3. 安裝 PowerShell

PowerShell 是我們要在 Windows Terminal 裡使用的指令環境。

1. 打開 Microsoft Store。
2. 搜尋 `PowerShell`。
3. 點選 Microsoft 出版的 PowerShell。
4. 按「取得」或「安裝」。

如果你的電腦已經有 PowerShell，也可以跳過這一步。

### 4. 打開 Windows Terminal

1. 在 Windows 桌面左下角按「開始」。
2. 搜尋 `Terminal`。
3. 打開「Windows Terminal」。
4. 如果畫面上方顯示的是 `PowerShell`，就可以繼續。
5. 如果不是 PowerShell，按上方分頁旁邊的小箭頭，選 `PowerShell`。

### 5. 安裝 uv

`uv` 是這個專案用來自動安裝 Python 和需要套件的工具。

在 Windows Terminal 的 PowerShell 裡，複製下面這整行，貼上後按 Enter：

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

安裝完成後，請關掉 Windows Terminal。

## 第一次使用：準備專案

### 1. 下載這個專案

在這個專案的 GitHub 網頁上：

1. 點綠色的 `Code` 按鈕。
2. 點 `Download ZIP`。
3. 下載後解壓縮。
4. 建議把解壓縮後的資料夾放在桌面。

例如資料夾可能會長這樣：

```text
C:\Users\你的使用者名稱\Desktop\rad-test-main
```

### 2. 進入專案資料夾

- 點擊進入 `rad-test-main` 資料夾，裡面應該還會有一個 `rad-test-main` 資料夾，再次點擊進入，你應該會看到以下這些檔案

```text
rad-test-main/
  create_anki_deck.py   主要程式
  input/                放要轉換的 PDF
  output/               放產生的 .apkg Anki 牌組
  tests/                程式測試，一般使用者不用管
  pyproject.toml        專案套件設定
  uv.lock               鎖定套件版本，讓環境比較穩定
```

在空白處按滑鼠右鍵，點擊 `在終端機開啟`，

- 終端機 (Windows Terminal) 會打開
- 如果畫面上方的分頁顯示的是 `PowerShell`，就可以繼續。
- 如果不是 PowerShell，按上方分頁旁邊的小箭頭，選 `PowerShell`。

### 3. 安裝專案需要的東西

在終端機輸入：

```powershell
uv sync
```

這會下載一些必要套件，會花一點時間。至此，前置作業結束。

## 之後每次要轉 PDF 時怎麼做

### 1. 把 PDF 放進 input 資料夾

把全國聯合考的檔案轉成 PDF，複製到專案裡的 `input/` 資料夾。

例如：

```text
rad-test/
  input/
    你的測驗.pdf
```

### 2. 執行轉換

**在專案資料夾裡 (在 `rad-test-main`，而非 `input`)** 開啟終端機，然後輸入：

```powershell
uv run create_anki_deck.py
```

如果成功，你會看到進度條在跑。

### 3. 找到產生的 Anki 檔案

轉好的 `.apkg` 檔案會出現在專案裡的 `output/` 資料夾。

例如：

```text
rad-test/
  output/
    你的測驗.apkg
```

### 4. 匯入 Anki

1. 點擊 `.apkg` 檔案，就會直接匯入 Anki。

所有牌組共用同一個筆記類型「放射科閱片圖對圖模型」，正反面模板固定不變。

**如果以前匯入過同一份考題的舊版牌組**（筆記類型名稱後面帶有檔名），重新匯入時請在匯入畫面勾選「合併筆記類型」（Merge notetypes），否則 Anki 會略過這些卡片，不會更新內容。

牌組名稱只取檔名中的日期（`YYYYMMDD`），例如 `20260206`；檔名沒有日期時使用完整檔名。

**注意：重新匯入同一份考題會用新內容覆蓋卡片，自己寫在卡片背面的筆記會消失。** 已經有筆記的考題請不要直接重新匯入，或先匯出備份。

## 資料夾說明

```text
rad-test/
  create_anki_deck.py   主要程式
  input/                放要轉換的 PDF
  output/               放產生的 .apkg Anki 牌組
  tests/                程式測試，一般使用者不用管
  pyproject.toml        專案套件設定
  uv.lock               鎖定套件版本，讓環境比較穩定
```

## 常見問題

### Windows Terminal 找不到 uv

請先關掉 Windows Terminal，再重新打開一次，然後輸入：

```powershell
uv --version
```

如果還是不行，重新執行安裝 uv 的指令。

### Windows Terminal 說找不到 create_anki_deck.py

代表你目前不在專案資料夾裡。

請先用 `cd` 回到專案資料夾，例如：

```powershell
cd "$HOME\Desktop\rad-test-main"
```

再執行：

```powershell
uv run create_anki_deck.py
```

### 程式說 input 裡沒有 PDF

請確認你的 PDF 已經放進 `input/` 資料夾，而且副檔名是 `.pdf`。

### 產生的卡片不是 50 張

程式預期每份 PDF 有 50 張卡。如果不是 50 張，通常代表 PDF 裡的題目或答案標記沒有被正確辨識。

程式會列出缺少題目或缺少答案的編號，請回頭檢查原始 PDF。

### 狀態顯示「需檢查」

即使有 50 張卡，下列情況也會列出警告，請對照原始 PDF 的該頁：

- 某一頁找不到題號，因此沒有放進任何卡片
- 同一題的頁面不連續
- 同一頁有兩個一樣大的題號

題號（如 `Q01`、`A01`、`Q13(1/2)`、`Q11-1/2`）必須放在頁面左上角，每頁只屬於一題。

### 要不要碰 tests 資料夾？

一般使用者不用碰。

`tests/` 是給維護程式的人用的，確保以後修改程式時，不會不小心改壞 Anki ID、背面模板或錯誤偵測。

## 給會開發的人

執行測試：

```powershell
uv run pytest
```

同步依賴：

```powershell
uv sync
```

新增一般套件：

```powershell
uv add 套件名稱
```

新增開發用套件：

```powershell
uv add --dev 套件名稱
```

注意：PDF 函式庫使用 `PyMuPDF` / `pymupdf`。不要安裝 PyPI 上另一個不相關的 `fitz` 套件。

## 官方參考連結

- Anki：[https://apps.ankiweb.net](https://apps.ankiweb.net)
- Windows Terminal：[Microsoft 官方文件](https://learn.microsoft.com/windows/terminal/install)
- PowerShell：[Microsoft 官方文件](https://learn.microsoft.com/powershell/scripting/install/installing-powershell-on-windows)
- uv：[官方安裝文件](https://github.com/astral-sh/uv/blob/main/docs/getting-started/installation.md)
