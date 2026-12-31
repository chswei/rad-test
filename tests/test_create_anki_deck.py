import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import zipfile

from PIL import Image
from rich.console import Console

import create_anki_deck as decker


def test_stable_anki_id_does_not_depend_on_python_hash_seed():
    code = (
        "import create_anki_deck as decker; "
        "print(decker.stable_anki_id('example deck')); "
        "print(decker.stable_anki_id('example deck', 'model'))"
    )
    outputs = []

    for seed in ("1", "2"):
        env = os.environ.copy()
        env["PYTHONHASHSEED"] = seed
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=os.getcwd(),
            env=env,
            check=True,
            text=True,
            capture_output=True,
        )
        outputs.append(result.stdout)

    assert outputs[0] == outputs[1]


def test_anki_deck_name_keeps_only_the_date():
    assert decker.anki_deck_name("20260206_住院醫師閱片測驗題目及答案_雙和出題.pptx") == "20260206"
    assert decker.anki_deck_name("閱片測驗20261120") == "20261120"
    assert decker.anki_deck_name("Bob's exam") == "Bob's exam"


def test_build_card_report_flags_missing_pairs_and_card_count():
    report = decker.build_card_report(
        question_images={"01": "q01.png", "02": "q02.png"},
        answer_images={"02": "a02.png", "03": "a03.png"},
        expected_cards=2,
    )

    assert report.num_cards == 1
    assert report.missing_answers == ["01"]
    assert report.missing_questions == ["03"]
    assert report.wrong_card_count is True
    assert report.success is False


def test_anki_card_back_shows_question_and_answer_images():
    model = decker.build_anki_model()
    template = model.templates[0]

    assert template["qfmt"] == "{{QuestionImage}}"
    assert "{{QuestionImage}}" in template["afmt"]
    assert "{{AnswerImage}}" in template["afmt"]
    assert template["afmt"].index("{{QuestionImage}}") < template["afmt"].index("{{AnswerImage}}")


def test_notes_below_answer_share_one_left_aligned_padded_layout():
    css = decker.build_anki_model().css
    [answer] = re.findall(r"^\.answer \{(.*?)\}", css, re.S | re.M)
    [radquiz] = re.findall(r"^\.answer \.radquiz \{(.*?)\}", css, re.S | re.M)

    assert "text-align: left" in answer
    assert "padding: 0 var(--note-pad)" in answer
    # 有外框的筆記不可再疊加自己的留白
    assert "padding: 0 !important" in radquiz


def make_doc(pages):
    """每頁為 (x, y, 字級, 文字) 的列表。"""
    doc = decker.fitz.open()
    for items in pages:
        page = doc.new_page(width=960, height=540)
        for x, y, size, text in items:
            fontname = "helv" if text.isascii() else "china-t"
            page.insert_text((x, y), text, fontsize=size, fontname=fontname)
    return doc


def page_numbers(regions):
    return {num: [index + 1 for index, _ in pages] for num, pages in regions.items()}


def test_find_markers_accepts_supported_marker_formats():
    markers = ["Q015", "A015", "Q013(1/2)", "Q013(2/2)", "A013", "Q11-1/2", "Q11-2/2", "A11-1", "Q2:", "A2."]
    doc = make_doc([[(5, 40, 30, marker)] for marker in markers])

    q_regions, a_regions, warnings = decker.find_markers_and_regions(doc)

    assert page_numbers(q_regions) == {"15": [1], "13": [3, 4], "11": [6, 7], "02": [9]}
    assert page_numbers(a_regions) == {"15": [2], "13": [5], "11": [8], "02": [10]}
    assert warnings == []


def test_marker_glued_to_adjacent_text_box_is_recognized():
    marker = "Q11-2/2"
    width = decker.fitz.get_text_length(marker, fontsize=30)
    doc = make_doc([[(5, 40, 30, marker), (5 + width, 45, 24, "48y/o female")]])
    assert "Q11-2/248y/o" in [word[4] for word in doc[0].get_text("words")]

    q_regions, _, warnings = decker.find_markers_and_regions(doc)

    assert page_numbers(q_regions) == {"11": [1]}
    assert warnings == []


def test_sub_questions_and_body_text_are_not_markers():
    doc = make_doc([
        [(5, 40, 30, "Q01")],
        [(5, 40, 30, "A01")],
        [(5, 40, 30, "Q20(1/2)"), (176, 75, 20, "Q1 : What sign is it ?")],
        [(5, 40, 30, "Q20(2/2)"), (176, 75, 20, "Q2 : What is your diagnosis ?")],
        [(5, 40, 30, "A20"), (50, 300, 30, "Stenosis of the A1 segment")],
    ])

    q_regions, a_regions, warnings = decker.find_markers_and_regions(doc)

    assert page_numbers(q_regions) == {"01": [1], "20": [3, 4]}
    assert page_numbers(a_regions) == {"01": [2], "20": [5]}
    assert all(rect == doc[index].rect for pages in q_regions.values() for index, rect in pages)
    # 與主標記一樣大的疑似題號仍要提醒
    assert len(warnings) == 1
    assert "A01" in warnings[0]


def test_unmarked_and_non_contiguous_pages_are_reported():
    doc = make_doc([
        [(300, 200, 30, "Cover")],
        [(5, 40, 30, "Q01")],
        [(5, 40, 30, "A 34 y/o female")],
        [(5, 40, 30, "A01")],
        [(5, 40, 30, "Q01")],
    ])

    q_regions, _, warnings = decker.find_markers_and_regions(doc)

    assert page_numbers(q_regions) == {"01": [2, 5]}
    assert len(warnings) == 2
    assert "第 3 頁" in warnings[0]
    assert "Q01 的頁面不連續" in warnings[1]
    images = {"01": "x.jpg"}
    assert not decker.build_card_report(images, images, expected_cards=1, warnings=warnings).success


def test_special_answer_number_ignores_medical_record_number():
    doc = make_doc([
        [(5, 40, 30, "Q07"), (50, 300, 20, "病歷編號:123")],
        [(50, 100, 20, "編號:7")],
        [(50, 100, 20, "病歷編號:123")],
    ])

    q_regions, a_regions, warnings = decker.find_markers_and_regions(doc)

    assert page_numbers(q_regions) == {"07": [1]}
    assert page_numbers(a_regions) == {"07": [2]}
    assert "第 3 頁" in warnings[0]


def read_package(path, tmp_path):
    with zipfile.ZipFile(path) as package:
        media = json.loads(package.read("media"))
        images = {name: Image.open(io.BytesIO(package.read(key))).size for key, name in media.items()}
        db_path = tmp_path / "collection.db"
        db_path.write_bytes(package.read("collection.anki2"))
    connection = sqlite3.connect(db_path)
    try:
        fields = [row[0].split("\x1f") for row in connection.execute("select flds from notes")]
        models = json.loads(connection.execute("select models from col").fetchone()[0])
        decks = {d["name"] for d in json.loads(connection.execute("select decks from col").fetchone()[0]).values()}
    finally:
        connection.close()
    return fields, images, models, decks


def test_pdf_to_apkg_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(decker, "OUTPUT_DIR", str(tmp_path / "output"))
    model_definitions = []

    for name, deck_name in (("Bob's exam", "Bob's exam"), ("20260206_second", "20260206")):
        pdf_path = tmp_path / f"{name}.pdf"
        make_doc([
            [(5, 40, 30, "Q20(1/2)"), (176, 75, 20, "Q1 : What sign is it ?")],
            [(5, 40, 30, "Q20(2/2)")],
            [(5, 40, 30, "A20")],
        ]).save(pdf_path)

        result = decker.process_pdf(str(pdf_path), output_console=Console(record=True))

        assert result.num_cards == 1
        assert result.report.warnings == []
        fields, images, models, decks = read_package(result.output_file, tmp_path)
        [(front, back)] = fields
        [front_image] = re.findall(r"<img src='([^']+)'>", front)
        [back_image] = re.findall(r"<img src='([^']+)'>", back)
        assert deck_name in decks
        assert images == {front_image: (2400, 2700), back_image: (2400, 1350)}
        [model] = [m for m in models.values() if m["name"] == decker.ANKI_MODEL_NAME]
        model_definitions.append((model["id"], model["flds"], model["tmpls"], model["css"]))

    assert model_definitions[0] == model_definitions[1]


def test_failed_pdf_reports_error_and_stale_output(tmp_path, monkeypatch):
    monkeypatch.setattr(decker, "OUTPUT_DIR", str(tmp_path))
    (tmp_path / "broken.pdf").write_text("junk")
    (tmp_path / "broken.apkg").write_text("old")
    console = Console(record=True, width=300)

    result = decker.process_pdf(str(tmp_path / "broken.pdf"), output_console=console)
    decker.print_card_report(result.report, console)

    output = console.export_text()
    assert result.success is False
    assert "處理失敗" in output
    assert "舊檔" in output
    assert "卡片數量" not in output


def test_extract_images_closes_source_images_after_merging(tmp_path, monkeypatch):
    class FakeRect:
        width = 100
        height = 100
        y0 = 0

    class FakePixmap:
        def save(self, path, **kwargs):
            pass

    class FakePage:
        def get_pixmap(self, dpi, clip):
            return FakePixmap()

    class FakeDoc:
        def __getitem__(self, page_index):
            return FakePage()

    class FakeImage:
        size = (10, 10)

        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True

    class FakeMergedImage:
        def paste(self, image, position):
            pass

        def save(self, path, **kwargs):
            pass

    opened_images = []

    def fake_open(path):
        image = FakeImage()
        opened_images.append(image)
        return image

    monkeypatch.setattr(decker.Image, "open", fake_open)
    monkeypatch.setattr(decker.Image, "new", lambda *args: FakeMergedImage())

    image_map, media_paths = decker.extract_images(
        FakeDoc(),
        {"01": [(0, FakeRect()), (1, FakeRect())]},
        "Q",
        str(tmp_path),
        "deck",
    )

    assert image_map == {"01": "deck_Q01.jpg"}
    assert media_paths == [str(tmp_path / "deck_Q01.jpg")]
    assert opened_images
    assert all(image.closed for image in opened_images)


def test_main_returns_failure_when_any_pdf_processing_fails(tmp_path, monkeypatch):
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    input_dir.mkdir()
    output_dir.mkdir()
    (input_dir / "broken.pdf").write_bytes(b"%PDF-1.4\n")

    monkeypatch.setattr(decker, "INPUT_DIR", str(input_dir))
    monkeypatch.setattr(decker, "OUTPUT_DIR", str(output_dir))
    monkeypatch.setattr(
        decker,
        "process_pdf",
        lambda pdf_path, progress=None, step_task_ids=None, overall_task_id=None, progress_label=None, output_console=None: decker.ProcessingResult(
            deck_name="broken",
            output_file=str(output_dir / "broken.apkg"),
            num_cards=0,
            report=decker.CardReport(
                num_cards=0,
                missing_answers=["01"],
                missing_questions=[],
                wrong_card_count=True,
            ),
            success=False,
        ),
    )

    assert decker.main() == 1


def test_main_renders_summary_table_for_processed_pdfs(tmp_path, monkeypatch):
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    input_dir.mkdir()
    output_dir.mkdir()
    (input_dir / "alpha.pdf").write_bytes(b"%PDF-1.4\n")
    (input_dir / "beta.pdf").write_bytes(b"%PDF-1.4\n")

    monkeypatch.setattr(decker, "INPUT_DIR", str(input_dir))
    monkeypatch.setattr(decker, "OUTPUT_DIR", str(output_dir))
    monkeypatch.setattr(
        decker,
        "process_pdf",
        lambda pdf_path, progress=None, step_task_ids=None, overall_task_id=None, progress_label=None, output_console=None: decker.ProcessingResult(
            deck_name=os.path.splitext(os.path.basename(pdf_path))[0],
            output_file=str(output_dir / f"{os.path.splitext(os.path.basename(pdf_path))[0]}.apkg"),
            num_cards=50,
            report=decker.CardReport(
                num_cards=50,
                missing_answers=[],
                missing_questions=[],
                wrong_card_count=False,
            ),
            success=True,
        ),
    )

    console = Console(record=True, force_terminal=True, width=120)

    assert decker.main(console=console) == 0

    output = console.export_text()
    assert "全國聯合考 PDF 轉 Anki 卡片" in output
    assert "處理結果" in output
    assert "alpha" in output
    assert "beta" in output
    assert "50" in output
    assert "成功" in output


def test_process_pdf_renders_four_step_progress_rows(tmp_path, monkeypatch):
    class FakeDoc:
        def close(self):
            pass

    questions = {f"{num:02d}": f"q{num:02d}.png" for num in range(1, 51)}
    answers = {f"{num:02d}": f"a{num:02d}.png" for num in range(1, 51)}

    monkeypatch.setattr(decker, "OUTPUT_DIR", str(tmp_path / "output"))
    monkeypatch.setattr(decker.fitz, "open", lambda pdf_path: FakeDoc())
    monkeypatch.setattr(decker, "find_markers_and_regions", lambda doc: (questions, answers, []))
    monkeypatch.setattr(
        decker,
        "extract_images",
        lambda doc, regions, prefix, temp_dir, deck_name: (
            {num: f"{deck_name}_{prefix}{num}.png" for num in regions},
            [str(tmp_path / f"{deck_name}_{prefix}{num}.png") for num in regions],
        ),
    )
    monkeypatch.setattr(decker, "create_anki_deck", lambda *args: 50)

    console = Console(record=True, force_terminal=True, width=120)

    with decker.build_progress(console) as progress:
        step_tasks = decker.add_pdf_step_tasks(progress)
        result = decker.process_pdf(
            str(tmp_path / "sample.pdf"),
            progress=progress,
            step_task_ids=step_tasks,
            output_console=console,
        )

    output = console.export_text()
    assert result.success is True
    assert "- sample | 步驟 1/4: 定位問題與答案區域" in output
    assert "步驟 1/4: 定位問題與答案區域" in output
    assert "找到 50 個問題和 50 個答案" in output
    assert "步驟 2/4: 擷取問題圖片" in output
    assert "成功處理 50 張問題圖片" in output
    assert "步驟 3/4: 擷取答案圖片" in output
    assert "成功處理 50 張答案圖片" in output
    assert "步驟 4/4: 產生 Anki 卡片" in output
    assert "成功建立 50 張卡片" in output
    assert "sample | 完成 50 張卡片" not in output
    assert "完成 步驟 1/4" not in output


def test_summary_table_title_is_left_aligned():
    console = Console(record=True, force_terminal=True, width=80)
    report = decker.CardReport(
        num_cards=50,
        missing_answers=[],
        missing_questions=[],
        wrong_card_count=False,
    )
    result = decker.ProcessingResult(
        deck_name="sample",
        output_file="output/sample.apkg",
        num_cards=50,
        report=report,
        success=True,
    )

    decker.render_summary_table([result], console)

    output = console.export_text()
    title_line = next(line for line in output.splitlines() if "處理結果" in line)
    assert title_line.startswith("處理結果")


def test_process_pdf_advances_overall_progress_by_step(tmp_path, monkeypatch):
    class FakeDoc:
        def close(self):
            pass

    questions = {f"{num:02d}": f"q{num:02d}.png" for num in range(1, 51)}
    answers = {f"{num:02d}": f"a{num:02d}.png" for num in range(1, 51)}

    monkeypatch.setattr(decker, "OUTPUT_DIR", str(tmp_path / "output"))
    monkeypatch.setattr(decker.fitz, "open", lambda pdf_path: FakeDoc())
    monkeypatch.setattr(decker, "find_markers_and_regions", lambda doc: (questions, answers, []))
    monkeypatch.setattr(
        decker,
        "extract_images",
        lambda doc, regions, prefix, temp_dir, deck_name: (
            {num: f"{deck_name}_{prefix}{num}.png" for num in regions},
            [str(tmp_path / f"{deck_name}_{prefix}{num}.png") for num in regions],
        ),
    )
    monkeypatch.setattr(decker, "create_anki_deck", lambda *args: 50)

    console = Console(record=True, force_terminal=True, width=120)

    with decker.build_progress(console) as progress:
        overall_task = progress.add_task("整體進度", total=len(decker.PDF_STEPS))
        step_tasks = decker.add_pdf_step_tasks(progress)
        decker.process_pdf(
            str(tmp_path / "sample.pdf"),
            progress=progress,
            step_task_ids=step_tasks,
            overall_task_id=overall_task,
            output_console=console,
        )

        overall = progress.tasks[0]
        assert overall.completed == len(decker.PDF_STEPS)
        assert overall.total == len(decker.PDF_STEPS)


def test_progress_keeps_completed_step_rows_for_multiple_pdfs(tmp_path, monkeypatch):
    class FakeDoc:
        def close(self):
            pass

    questions = {f"{num:02d}": f"q{num:02d}.png" for num in range(1, 51)}
    answers = {f"{num:02d}": f"a{num:02d}.png" for num in range(1, 51)}

    monkeypatch.setattr(decker, "OUTPUT_DIR", str(tmp_path / "output"))
    monkeypatch.setattr(decker.fitz, "open", lambda pdf_path: FakeDoc())
    monkeypatch.setattr(decker, "find_markers_and_regions", lambda doc: (questions, answers, []))
    monkeypatch.setattr(
        decker,
        "extract_images",
        lambda doc, regions, prefix, temp_dir, deck_name: (
            {num: f"{deck_name}_{prefix}{num}.png" for num in regions},
            [str(tmp_path / f"{deck_name}_{prefix}{num}.png") for num in regions],
        ),
    )
    monkeypatch.setattr(decker, "create_anki_deck", lambda *args: 50)

    console = Console(record=True, force_terminal=True, width=160)

    with decker.build_progress(console) as progress:
        overall_task = progress.add_task("整體進度", total=2 * len(decker.PDF_STEPS))

        alpha_steps = decker.add_pdf_step_tasks(progress, "alpha")
        decker.process_pdf(
            str(tmp_path / "alpha.pdf"),
            progress=progress,
            step_task_ids=alpha_steps,
            overall_task_id=overall_task,
            output_console=console,
        )

        beta_steps = decker.add_pdf_step_tasks(progress, "beta")
        decker.process_pdf(
            str(tmp_path / "beta.pdf"),
            progress=progress,
            step_task_ids=beta_steps,
            overall_task_id=overall_task,
            output_console=console,
        )

    output = console.export_text()
    assert "alpha | 步驟 1/4: 定位問題與答案區域" in output
    assert "alpha | 步驟 4/4: 產生 Anki 卡片" in output
    assert "beta | 步驟 1/4: 定位問題與答案區域" in output
    assert "beta | 步驟 4/4: 產生 Anki 卡片" in output


def test_process_pdf_can_use_short_progress_label(tmp_path, monkeypatch):
    class FakeDoc:
        def close(self):
            pass

    questions = {f"{num:02d}": f"q{num:02d}.png" for num in range(1, 51)}
    answers = {f"{num:02d}": f"a{num:02d}.png" for num in range(1, 51)}

    monkeypatch.setattr(decker, "OUTPUT_DIR", str(tmp_path / "output"))
    monkeypatch.setattr(decker.fitz, "open", lambda pdf_path: FakeDoc())
    monkeypatch.setattr(decker, "find_markers_and_regions", lambda doc: (questions, answers, []))
    monkeypatch.setattr(
        decker,
        "extract_images",
        lambda doc, regions, prefix, temp_dir, deck_name: (
            {num: f"{deck_name}_{prefix}{num}.png" for num in regions},
            [str(tmp_path / f"{deck_name}_{prefix}{num}.png") for num in regions],
        ),
    )
    monkeypatch.setattr(decker, "create_anki_deck", lambda *args: 50)

    console = Console(record=True, force_terminal=True, width=160)

    with decker.build_progress(console) as progress:
        step_tasks = decker.add_pdf_step_tasks(progress, "檔案 1/2")
        decker.process_pdf(
            str(tmp_path / "very_long_pdf_name.pdf"),
            progress=progress,
            step_task_ids=step_tasks,
            progress_label="檔案 1/2",
            output_console=console,
        )

    output = console.export_text()
    assert "檔案 1/2 | 步驟 1/4: 定位問題與答案區域" in output
    assert "檔案 1/2 | 步驟 4/4: 產生 Anki 卡片" in output
    assert "very_long_pdf_name | 步驟" not in output
