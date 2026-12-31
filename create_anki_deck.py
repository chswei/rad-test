import pymupdf as fitz
import genanki
from PIL import Image
from dataclasses import dataclass, field
import glob
import hashlib
import os
import re
import shutil
import sys

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.progress import (
    BarColumn,
    Progress,
    SpinnerColumn,
    TaskProgressColumn,
    TextColumn,
    TimeElapsedColumn,
)
from rich.table import Table

# --- 組態設定 ---
INPUT_DIR = "input"
OUTPUT_DIR = "output"
# 所有牌組共用同一個筆記類型。ID、名稱、欄位與模板請保持固定，
# 否則 Anki 匯入時會產生另一個筆記類型。
ANKI_MODEL_ID = 1702026050
ANKI_MODEL_NAME = "放射科閱片圖對圖模型"
EXPECTED_CARDS = 50
# Anki 會依裝置大小縮放圖片；180 DPI 可在細節與檔案大小間取得平衡，
# JPEG 則能大幅減少放射科影像相較於 PNG 所佔的容量。
IMAGE_DPI = 180
IMAGE_JPEG_QUALITY = 90
IMAGE_EXTENSION = ".jpg"

# 題號標記：Q01、A5、Q013(1/2)、Q11-1/2、Q1.、Q2: 等
MARKER_PATTERN = re.compile(
    r"^([QA])(\d{1,3})(?:-\d+(?:/\d+)?|\(\d+(?:/\d+)?\))?[.:：、]?$", re.IGNORECASE
)
# 特殊答案格式：編號:xx（排除「病歷編號:123」這類其他編號）
SPECIAL_ANSWER_PATTERN = re.compile(r"(?:(?<![\u4e00-\u9fff])|(?<=出題)|(?<=題目))編號[:：](\d{1,3})(?!\d)")
# 題號標記必須位於頁面左上角的這個比例範圍內，避免誤認內文的 Q1、A1
MARKER_AREA_RATIO = 0.25
# 字高達主標記的這個比例，才視為可能是另一題的標記
SIMILAR_MARKER_HEIGHT_RATIO = 0.9
console = Console()

STEP_FIND_REGIONS = "find_regions"
STEP_QUESTION_IMAGES = "question_images"
STEP_ANSWER_IMAGES = "answer_images"
STEP_CREATE_DECK = "create_deck"
PDF_STEPS = [
    (STEP_FIND_REGIONS, "步驟 1/4: 定位問題與答案區域"),
    (STEP_QUESTION_IMAGES, "步驟 2/4: 擷取問題圖片"),
    (STEP_ANSWER_IMAGES, "步驟 3/4: 擷取答案圖片"),
    (STEP_CREATE_DECK, "步驟 4/4: 產生 Anki 卡片"),
]


@dataclass
class CardReport:
    num_cards: int
    missing_answers: list[str]
    missing_questions: list[str]
    wrong_card_count: bool
    warnings: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def success(self):
        return not (
            self.missing_answers
            or self.missing_questions
            or self.wrong_card_count
            or self.warnings
            or self.error
        )


@dataclass
class ProcessingResult:
    deck_name: str
    output_file: str
    num_cards: int
    report: CardReport
    success: bool


def stable_anki_id(value, namespace=""):
    """產生跨執行程序穩定的 Anki deck/model ID。"""
    digest = hashlib.sha256(f"rad-test:{namespace}:{value}".encode("utf-8")).hexdigest()
    stable_id = int(digest[:16], 16) % (10**10)
    return stable_id or 1


def anki_deck_name(file_stem):
    """取檔名中的 YYYYMMDD 作為 Anki 牌組名；檔名沒有日期時沿用檔名。"""
    match = re.search(r"(?<!\d)20\d{6}(?!\d)", file_stem)
    return match.group() if match else file_stem


def build_card_report(question_images, answer_images, expected_cards=EXPECTED_CARDS, warnings=()):
    paired_nums = set(question_images) & set(answer_images)
    missing_answers = sorted(set(question_images) - set(answer_images))
    missing_questions = sorted(set(answer_images) - set(question_images))
    num_cards = len(paired_nums)
    wrong_card_count = expected_cards is not None and num_cards != expected_cards

    return CardReport(
        num_cards=num_cards,
        missing_answers=missing_answers,
        missing_questions=missing_questions,
        wrong_card_count=wrong_card_count,
        warnings=list(warnings),
    )


def print_card_report(report, output_console=None):
    output_console = output_console or console
    if report.error:
        output_console.print(f"[bold red]處理失敗:[/] {escape(report.error)}")
        return
    if report.missing_answers:
        output_console.print(f"[bold red]缺少答案的題號:[/] {', '.join(report.missing_answers)}")
    if report.missing_questions:
        output_console.print(f"[bold red]缺少題目的答案編號:[/] {', '.join(report.missing_questions)}")
    if report.wrong_card_count:
        output_console.print(
            f"[bold yellow]警告:[/] 最終產生的卡片數量為 {report.num_cards}，"
            f"不等於預期的 {EXPECTED_CARDS} 張。請檢查原檔案格式。"
        )
    for warning in report.warnings:
        output_console.print(f"[bold yellow]警告:[/] {escape(warning)}")


def build_progress(console):
    return Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]- {task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        TimeElapsedColumn(),
        console=console,
    )


def format_step_label(step_label, deck_name=None):
    return f"{deck_name} | {step_label}" if deck_name else step_label


def add_pdf_step_tasks(progress, deck_name=None):
    return {
        step_key: progress.add_task(format_step_label(step_label, deck_name), total=1)
        for step_key, step_label in PDF_STEPS
    }


def update_overall_progress(progress, overall_task_id):
    if not progress or overall_task_id is None:
        return

    progress.advance(overall_task_id)
    task = next(task for task in progress.tasks if task.id == overall_task_id)
    progress.update(
        overall_task_id,
        description=f"整體進度 | 已完成 {int(task.completed)}/{int(task.total)}",
    )


def complete_pdf_step(progress, step_task_ids, step_key, detail, overall_task_id=None, deck_name=None):
    if not progress or not step_task_ids:
        return

    task_id = step_task_ids[step_key]
    step_label = next(label for key, label in PDF_STEPS if key == step_key)
    row_label = format_step_label(step_label, deck_name)
    progress.update(
        task_id,
        description=f"{row_label} | {detail}",
        completed=1,
    )
    update_overall_progress(progress, overall_task_id)


def render_summary_table(results, output_console):
    table = Table(title="處理結果", title_justify="left", show_lines=True)
    table.add_column("PDF", style="cyan", overflow="fold")
    table.add_column("卡片數", justify="right")
    table.add_column("狀態", justify="center")

    for result in results:
        status = "[green]成功[/]" if result.success else "[red]需檢查[/]"
        table.add_row(
            result.deck_name,
            str(result.num_cards),
            status,
        )

    output_console.print(table)


def build_anki_model():
    """建立所有牌組共用的固定筆記類型。"""
    return genanki.Model(
        ANKI_MODEL_ID,
        ANKI_MODEL_NAME,
        fields=[{'name': 'QuestionImage'}, {'name': 'AnswerImage'}],
        templates=[{
            'name': 'Card 1',
            'qfmt': "{{QuestionImage}}",
            'afmt': """
<div class="question">{{QuestionImage}}</div>
<hr>
<div class="answer">{{AnswerImage}}</div>
""",
        }],
        css="""
.card {
  margin: 0;
  padding: 0;
  text-align: center;
  background: #111;
  color: #eee;
}
img {
  display: block;
  margin: 0 auto;
  max-width: 100%;
  max-height: 96vh;
  height: auto;
}
.question img,
.answer img {
  max-height: 46vh;
}
hr {
  border: 0;
  border-top: 1px solid #444;
  margin: 12px 0;
}
/* 答案圖下方的筆記：不論有沒有 .radquiz 外框，一律置左並保留相同的左右留白 */
.answer {
  --note-pad: clamp(20px, 4vw, 64px);
  padding: 0 var(--note-pad) 24px;
  text-align: left;
  line-height: 1.5;
}
.answer .radquiz {
  padding: 0 !important;
}
.answer :is(h1, h2, h3, h4, p, li, div, th, td) {
  text-align: left !important;
}
.answer :is(ul, ol) {
  margin: 0.5em 0;
  padding-left: 1.5em;
}
.answer li :is(ul, ol) {
  margin: 0;
}
.answer img {
  margin: 12px 0;
}
/* 答案圖本身維持置中，寬度不受筆記留白限制 */
.answer > img:first-child {
  margin: 0 0 0 50%;
  max-width: calc(100% + 2 * var(--note-pad));
  transform: translateX(-50%);
}
""")


def find_marker_candidates(page, texts):
    """從 (文字, 外框) 列表找出題號，返回可依「在左上角、字大、靠上、靠左」排序的候選。"""
    candidates = []
    for text, (x0, y0, _x1, y1) in texts:
        match = MARKER_PATTERN.match(text)
        if not match:
            continue
        in_marker_area = (
            x0 < page.rect.width * MARKER_AREA_RATIO and y0 < page.rect.height * MARKER_AREA_RATIO
        )
        kind, num = match.group(1).lower(), f"{int(match.group(2)):02d}"
        candidates.append((in_marker_area, y1 - y0, -y0, -x0, kind, num))
    return candidates


def find_page_marker(page):
    """
    找出一頁的主標記，返回 (類型, 題號, 其他疑似題號)；找不到時返回 None。

    只看左上角，並取字最大的標記，內文的「Q1: What sign?」或「A1 segment」不會被當成題號。
    """
    candidates = find_marker_candidates(page, [(w[4], w[:4]) for w in page.get_text("words")])
    if not any(c[0] for c in candidates):
        # 標記可能與相鄰文字框黏成一個字（如 Q11-2/248y/o），改用文字區段判讀
        spans = [
            (span["text"].strip(), span["bbox"])
            for block in page.get_text("dict")["blocks"]
            for line in block.get("lines", [])
            for span in line["spans"]
        ]
        candidates += find_marker_candidates(page, spans)

    main = max((c for c in candidates if c[0]), default=None)
    if main:
        _, height, _, _, kind, num = main
        others = {
            f"{c[4].upper()}{c[5]}"
            for c in candidates
            if c[4:] != (kind, num) and c[1] >= height * SIMILAR_MARKER_HEIGHT_RATIO
        }
        return kind, num, sorted(others)

    special_match = SPECIAL_ANSWER_PATTERN.search(page.get_text("text"))
    if special_match:
        return "a", f"{int(special_match.group(1)):02d}", []
    return None


def find_markers_and_regions(doc):
    """
    依每頁的主標記，將整頁歸給對應的問題或答案。

    返回 (問題區域, 答案區域, 警告)，區域為題號對應到 (頁碼, 截圖區域) 列表的字典。
    """
    regions = {"q": {}, "a": {}}
    warnings = []

    for i, page in enumerate(doc):
        marker = find_page_marker(page)
        if marker is None:
            # 第一個標記之前的頁面視為封面
            if regions["q"] or regions["a"]:
                warnings.append(f"第 {i + 1} 頁找不到題號，未放入任何卡片。")
            continue

        kind, num, others = marker
        if others:
            warnings.append(
                f"第 {i + 1} 頁歸為 {kind.upper()}{num}，但同頁還有疑似題號: {', '.join(others)}。"
            )
        regions[kind].setdefault(num, []).append((i, page.rect))

    for kind, items in regions.items():
        for num, pages in sorted(items.items()):
            page_nums = [page_index + 1 for page_index, _ in pages]
            if page_nums[-1] - page_nums[0] != len(page_nums) - 1:
                warnings.append(
                    f"{kind.upper()}{num} 的頁面不連續: 第 {', '.join(map(str, page_nums))} 頁。"
                )

    return regions["q"], regions["a"], warnings


def extract_images(doc, regions_dict, prefix, temp_dir, deck_name):
    """根據提供的區域列表，從PDF中精準截圖，並使用唯一檔名。"""
    image_map = {}
    media_paths = []
    # 避免引號等字元破壞卡片的 <img> 標籤
    media_prefix = re.sub(r"""[\\/:*?"'<>|&#%]""", "_", deck_name)

    for item_num, regions in sorted(regions_dict.items()):
        image_paths = []
        regions.sort(key=lambda r: (r[0], r[1].y0))
        
        for i, (page_index, crop_box) in enumerate(regions):
            if crop_box.height < 10 or crop_box.width < 10:
                continue
            page = doc[page_index]
            pix = page.get_pixmap(dpi=IMAGE_DPI, clip=crop_box)
            # --- 修正: 使用 deck_name 作為前綴，確保檔名唯一 ---
            temp_img_path = os.path.join(
                temp_dir,
                f"temp_{media_prefix}_{prefix}{item_num}_{i}{IMAGE_EXTENSION}",
            )
            pix.save(temp_img_path, jpg_quality=IMAGE_JPEG_QUALITY)
            image_paths.append(temp_img_path)

        if not image_paths:
            continue

        # --- 修正: 最終檔名也包含唯一前綴 ---
        final_image_filename = f"{media_prefix}_{prefix}{item_num}{IMAGE_EXTENSION}"
        final_image_path = os.path.join(temp_dir, final_image_filename)

        if len(image_paths) > 1:
            images = []
            try:
                images = [Image.open(p) for p in image_paths]
                widths, heights = zip(*(i.size for i in images))
                total_height = sum(heights)
                max_width = max(widths)
                merged_image = Image.new('RGB', (max_width, total_height), 'white')
                y_offset = 0
                for im in images:
                    merged_image.paste(im, (0, y_offset))
                    y_offset += im.size[1]
                merged_image.save(
                    final_image_path,
                    format="JPEG",
                    quality=IMAGE_JPEG_QUALITY,
                    optimize=True,
                )
            finally:
                for im in images:
                    im.close()
        else:
            shutil.move(image_paths[0], final_image_path)

        image_map[item_num] = final_image_filename
        media_paths.append(final_image_path)

    return image_map, media_paths

def create_anki_deck(deck_name, anki_output_file, question_images, answer_images, all_media_files):
    """使用圖片正反面建立Anki .apkg檔案。"""
    # 牌組名只留日期；筆記 GUID 與圖檔名仍用完整檔名，避免同日期的不同考題互相覆蓋
    anki_name = anki_deck_name(deck_name)
    deck_id = stable_anki_id(anki_name, "deck")
    my_model = build_anki_model()
    my_deck = genanki.Deck(deck_id, anki_name)

    for q_num, q_filename in sorted(question_images.items()):
        if q_num in answer_images:
            a_filename = answer_images[q_num]
            # --- 修正: 移除 os.path.basename，因為檔名已經是乾淨的 ---
            front_content = f"<!-- {q_filename} -->\n<img src='{q_filename}'>"
            back_content = f"<img src='{a_filename}'>"
            my_note = genanki.Note(
                model=my_model,
                fields=[front_content, back_content],
                guid=genanki.guid_for(deck_name, q_num),
            )
            my_deck.add_note(my_note)

    my_package = genanki.Package(my_deck)
    my_package.media_files = all_media_files
    my_package.write_to_file(anki_output_file)
    
    return len(my_deck.notes)

def process_pdf(
    pdf_path,
    progress=None,
    step_task_ids=None,
    overall_task_id=None,
    progress_label=None,
    output_console=None,
):
    """處理單一PDF檔案的完整流程。"""
    output_console = output_console or console
    
    deck_name = os.path.basename(os.path.splitext(pdf_path)[0])
    step_label_prefix = progress_label or deck_name
    anki_output_file = os.path.join(OUTPUT_DIR, deck_name + ".apkg")
    
    temp_dir = os.path.join(OUTPUT_DIR, f"temp_images_for_{deck_name}")
    if os.path.exists(temp_dir):
        shutil.rmtree(temp_dir)
    os.makedirs(temp_dir)

    doc = None
    try:
        doc = fitz.open(pdf_path)
        
        q_regions, a_regions, warnings = find_markers_and_regions(doc)
        complete_pdf_step(
            progress,
            step_task_ids,
            STEP_FIND_REGIONS,
            f"找到 {len(q_regions)} 個問題和 {len(a_regions)} 個答案。",
            overall_task_id,
            step_label_prefix,
        )

        question_images, q_media = extract_images(doc, q_regions, "Q", temp_dir, deck_name)
        complete_pdf_step(
            progress,
            step_task_ids,
            STEP_QUESTION_IMAGES,
            f"成功處理 {len(question_images)} 張問題圖片。",
            overall_task_id,
            step_label_prefix,
        )

        answer_images, a_media = extract_images(doc, a_regions, "A", temp_dir, deck_name)
        complete_pdf_step(
            progress,
            step_task_ids,
            STEP_ANSWER_IMAGES,
            f"成功處理 {len(answer_images)} 張答案圖片。",
            overall_task_id,
            step_label_prefix,
        )
        
        all_media_files = q_media + a_media
        report = build_card_report(question_images, answer_images, warnings=warnings)
        num_cards = create_anki_deck(deck_name, anki_output_file, question_images, answer_images, all_media_files)
        complete_pdf_step(
            progress,
            step_task_ids,
            STEP_CREATE_DECK,
            f"成功建立 {num_cards} 張卡片。",
            overall_task_id,
            step_label_prefix,
        )

        return ProcessingResult(
            deck_name=deck_name,
            output_file=anki_output_file,
            num_cards=num_cards,
            report=report,
            success=report.success,
        )

    except Exception as e:
        error = str(e)
        if os.path.exists(anki_output_file):
            error += f"（{anki_output_file} 是先前的舊檔，這次沒有更新）"
        report = CardReport(
            num_cards=0,
            missing_answers=[],
            missing_questions=[],
            wrong_card_count=False,
            error=error,
        )
        return ProcessingResult(
            deck_name=deck_name,
            output_file=anki_output_file,
            num_cards=0,
            report=report,
            success=False,
        )
    finally:
        if doc:
            doc.close()
        if os.path.exists(temp_dir):
            shutil.rmtree(temp_dir)

def main(console=None):
    """主執行函數，負責遍歷資料夾並處理所有PDF。"""
    output_console = console or globals()["console"]
    output_console.print(Panel.fit("全國聯合考 PDF 轉 Anki 卡片", style="bold cyan"))
    
    if not os.path.exists(INPUT_DIR):
        os.makedirs(INPUT_DIR)
        output_console.print(f"\n[bold yellow]輸入資料夾 '{INPUT_DIR}' 已建立。[/]")
        output_console.print("請將要處理的 PDF 檔案放入該資料夾後，再重新執行一次。")
        return 1
    
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    pdf_files = sorted(glob.glob(os.path.join(INPUT_DIR, '*.pdf')))
    
    if not pdf_files:
        output_console.print(f"\n[bold yellow]在 '{INPUT_DIR}' 中沒有找到任何 PDF 檔案。[/]")
        return 1
        
    output_console.print(f"\n在 [bold]{INPUT_DIR}[/] 中找到 [bold cyan]{len(pdf_files)}[/] 個 PDF 檔案。")

    results = []
    with build_progress(output_console) as progress:
        total_steps = len(pdf_files) * len(PDF_STEPS)
        overall_task = progress.add_task(f"整體進度 | 已完成 0/{total_steps}", total=total_steps)
        for index, pdf_path in enumerate(pdf_files, start=1):
            deck_name = os.path.basename(os.path.splitext(pdf_path)[0])
            step_task_ids = add_pdf_step_tasks(progress, f"檔案 {index}/{len(pdf_files)}")
            progress.update(overall_task, description=f"整體進度 | 正在處理 {deck_name}")
            result = process_pdf(
                pdf_path,
                progress=progress,
                step_task_ids=step_task_ids,
                overall_task_id=overall_task,
                progress_label=f"檔案 {index}/{len(pdf_files)}",
                output_console=output_console,
            )
            results.append(result)
            if not result.report.success:
                progress.update(overall_task, description=f"整體進度 | {deck_name} 需檢查")

    output_console.print()
    render_summary_table(results, output_console)
    output_console.print(f"輸出資料夾: [bold]{OUTPUT_DIR}[/]")

    failed_results = [result for result in results if not result.success]
    for result in failed_results:
        output_console.print(f"\n[bold yellow]{result.deck_name} 需要檢查:[/]")
        print_card_report(result.report, output_console)

    output_console.print("\n[bold green]全部處理完畢[/]" if not failed_results else "\n[bold yellow]全部處理完畢，部分檔案需要檢查[/]")
    return 0 if all(result.success for result in results) else 1

if __name__ == "__main__":
    sys.exit(main())
