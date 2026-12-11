"""Provider settings, grounded report generation, and immutable report history."""

import io
import json
import os
import re
import sqlite3
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor
from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field, SecretStr, field_validator


DATABASE = Path(os.environ.get("GEOLENS_REPORT_DB", Path(__file__).with_name("reports.sqlite3")))
PROVIDERS = [
    {"id": "deepseek", "label": "DeepSeek", "base_url": "https://api.deepseek.com", "model": "deepseek-chat"},
    {"id": "qwen", "label": "Локальная Qwen", "base_url": "http://localhost:11434/v1", "model": ""},
    {"id": "custom", "label": "OpenAI-совместимый API", "base_url": "", "model": ""},
]
NARRATIVE = {
    "abstract": "Реферат",
    "introduction": "Введение",
    "body": "Основная часть",
    "conclusion": "Заключение",
}
NUMBER_WORDS = re.compile(
    r"\b(?:полтор\w*|нул\w*|одиннадцат\w*|двенадцат\w*|"
    r"(?:три|четыр|пят|шест|сем|восем|девят)надцат\w*|"
    r"(?:два|три|пять|шесть|семь|восемь)десят\w*|"
    r"сорок\w*|девяност\w*|сто|ста|двести|триста|четыреста|"
    r"(?:пять|шесть|семь|восемь|девять)сот\w*|тысяч\w*|миллион\w*|миллиард\w*|"
    r"один|одна|одно|одну|одного|одной|дв[ае]|двух|двумя|три|тр[её]х|"
    r"четыре|четыр[её]х|пять|пяти|шесть|шести|семь|семи|восемь|восьми|"
    r"девять|девяти|десять|десяти|процент\w*|половин\w*|четверт\w*)\b",
    re.IGNORECASE,
)


class ProviderSettings(BaseModel):
    provider: Literal["deepseek", "qwen", "custom"]
    base_url: str = Field(max_length=1024)
    model: str = Field(min_length=1, max_length=200)
    api_key: SecretStr | None = None

    @field_validator("base_url")
    @classmethod
    def valid_url(cls, value):
        value = value.strip().rstrip("/")
        try:
            parts = urlsplit(value)
            valid = (parts.scheme in ("https", "http") and parts.hostname and
                     parts.username is None and not parts.query and not parts.fragment and
                     (parts.port is None or parts.port > 0) and
                     not any(char.isspace() or char == "\\" for char in value))
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("Укажите базовый URL HTTP(S) без логина, пароля и параметров.")
        return value

    @field_validator("model")
    @classmethod
    def valid_model(cls, name):
        if not name.strip():
            raise ValueError("Укажите имя модели провайдера.")
        return name.strip()


class ReportRequest(BaseModel):
    model: str


@contextmanager
def database():
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            connection.execute("""CREATE TABLE IF NOT EXISTS provider (
                id INTEGER PRIMARY KEY, provider TEXT, base_url TEXT, model TEXT, api_key TEXT
            )""")
            connection.execute("""CREATE TABLE IF NOT EXISTS reports (
                id TEXT PRIMARY KEY, created_at TEXT, model TEXT, version TEXT, docx BLOB
            )""")
            yield connection
    finally:
        connection.close()


def saved_settings():
    with database() as connection:
        return connection.execute(
            "SELECT provider, base_url, model, api_key FROM provider WHERE id = 1"
        ).fetchone()


def credentials(settings, saved):
    same_endpoint = saved and saved["provider"] == settings.provider and saved["base_url"] == settings.base_url
    key = settings.api_key.get_secret_value() if settings.api_key else ""
    return key or (saved["api_key"] if same_endpoint else "")


def completion(settings, messages, *, timeout):
    key = settings["api_key"]
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    try:
        with httpx.Client(timeout=timeout, follow_redirects=False) as client:
            response = client.post(
                f'{settings["base_url"]}/chat/completions',
                json={"model": settings["model"], "messages": messages, "stream": False},
                headers=headers,
            )
            response.raise_for_status()
    except httpx.TimeoutException:
        raise HTTPException(504, "Провайдер не ответил вовремя. Повторите запрос.") from None
    except httpx.HTTPStatusError as error:
        status = error.response.status_code
        if status in (401, 403):
            message = "Провайдер отклонил API-ключ или у ключа нет доступа к модели."
        elif status in (400, 404):
            message = f"Провайдер отклонил запрос (HTTP {status}). Проверьте base URL и имя модели."
        elif status in (402, 429):
            message = f"Проверьте баланс и лимиты провайдера (HTTP {status})."
        else:
            message = f"Ошибка провайдера (HTTP {status})."
        raise HTTPException(502, message) from None
    except (httpx.RequestError, httpx.InvalidURL, ValueError, UnicodeError):
        raise HTTPException(502, "Не удалось подключиться к провайдеру. Проверьте адрес, ключ и сеть.") from None
    try:
        text = response.json()["choices"][0]["message"]["content"]
        if isinstance(text, str) and text.strip():
            return text.strip()
    except (ValueError, KeyError, IndexError, TypeError):
        pass
    raise HTTPException(502, "Провайдер вернул пустой или несовместимый ответ.")


def narrative(settings, facts):
    text = completion(settings, [
        {"role": "system", "content": (
            "Напиши краткие русские абзацы для геологического отчёта только по фактам из JSON. "
            "Верни только JSON со строковыми ключами abstract, introduction, body, conclusion. "
            "Один абзац на раздел без заголовков, Markdown, чисел, числительных, координат, "
            "процентов и версий. Все численные данные добавит шаблон. "
            "Учти ограничения и пространственную проверку, если она описана. "
            "Не добавляй неподтверждённые сведения, измерения, выводы о новых месторождениях или ссылки."
        )},
        {"role": "user", "content": json.dumps(facts, ensure_ascii=False)},
    ], timeout=120)
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        text = fenced[1]
    try:
        sections = json.loads(text)
        if (isinstance(sections, dict) and sections.keys() == NARRATIVE.keys() and
                all(isinstance(value, str) and 0 < len(value.strip()) <= 1600
                    for value in sections.values())):
            for value in sections.values():
                normalized = unicodedata.normalize("NFKC", value)
                if (any(char.isnumeric() for char in value) or NUMBER_WORDS.search(normalized)
                        or (settings["api_key"] and settings["api_key"] in value)
                        or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", value)):
                    raise HTTPException(502, "Провайдер добавил числовые данные или недопустимые символы. Повторите генерацию.")
            return {key: value.strip() for key, value in sections.items()}
    except ValueError:
        pass
    raise HTTPException(502, "Провайдер вернул текст без всех требуемых разделов. Повторите генерацию.")


def format_value(value, precision=6):
    if isinstance(value, float):
        return f"{value:.{precision}f}".rstrip("0").rstrip(".").replace(".", ",")
    if isinstance(value, int) and not isinstance(value, bool):
        return f"{value:,}".replace(",", " ")
    return str(value)


def report_sections(facts, sections, date):
    quality = []
    validation = facts["validation"]
    if validation:
        quality.append(
            f'В верхних {validation["top_percent"]}% рейтинга на отложенных пространственных блоках '
            f'найдено {format_value(validation["found_expected"])} из {validation["deposits"]} известных месторождений. '
            "При равных оценках приведено ожидаемое число."
        )
        if "threshold" in validation:
            result = "выполнен" if validation["passed"] else "не выполнен"
            quality.append(f'Критерий пространственной проверки — минимум {validation["threshold"]}. '
                           f'Критерий {result}.')
    return [
        {"title": "Сводный отчёт о перспективности", "paragraphs": [
            facts["territory"], f'Модель — {facts["model"]}', f'Версия модели — {facts["version"]}', date,
        ]},
        {"title": "Реферат", "paragraphs": [sections["abstract"]]},
        {"title": "Содержание", "paragraphs": [
            "Реферат", "Введение", "Основная часть", "Заключение", "Список источников", "Приложения",
        ]},
        {"title": "Введение", "paragraphs": [sections["introduction"]]},
        {"title": "Основная часть", "paragraphs": [
            sections["body"],
            f'Ячеек в перспективных зонах — {format_value(facts["zone_cells"])}. '
            f'Зон — {format_value(facts["zone_count"])}. '
            f'Порог отбора — перцентиль {facts["cutoff_percent"]}%.',
            "В одну зону объединены ячейки, смежные по стороне.",
        ], "tables": [
            {"title": "Обучение модели", "columns": ["Показатель", "Значение"],
             "rows": [[item["label"], format_value(item["value"])] for item in facts["training"]]},
            {"title": "Вклад признаков", "columns": ["Признак", facts["axis"]],
             "rows": [[item["label"], format_value(item["value"])] for item in facts["contributions"]]},
        ]},
        {"title": "Заключение", "paragraphs": [sections["conclusion"], *quality, *facts["limitations"]]},
        {"title": "Список источников", "paragraphs": facts["sources"]},
        {"title": "Приложения", "paragraphs": [], "tables": [
            {"title": "Известные месторождения", "columns": ["Название", "Широта", "Долгота"],
             "rows": [[row["name"] or "Без названия", format_value(row["latitude"]), format_value(row["longitude"])]
                      for row in facts["deposits"]]},
            {"title": "Крупнейшие перспективные зоны",
             "columns": ["Ячеек", "Широта максимума", "Долгота максимума", "Оценка в максимуме"],
             "rows": [[format_value(row[key]) for key in ("cells", "latitude", "longitude", "score")]
                      for row in facts["zones"]]},
        ]},
    ]


def make_docx(sections):
    doc = Document()
    doc.core_properties.title = sections[0]["title"]
    doc.core_properties.author = "GeoLens"
    page = doc.sections[0]
    page.page_width, page.page_height = Mm(210), Mm(297)
    page.left_margin, page.right_margin = Mm(25), Mm(20)
    page.top_margin, page.bottom_margin = Mm(22), Mm(22)
    page.different_first_page_header_footer = True
    footer = page.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    page_number = OxmlElement("w:fldSimple")
    page_number.set(qn("w:instr"), "PAGE")
    footer._p.append(page_number)
    for name in ("Normal", "Title", "Heading 1", "Heading 2"):
        style = doc.styles[name]
        style.font.name = "Times New Roman"
        style.font.color.rgb = RGBColor(0, 0, 0)
        fonts = style.element.find("w:rPr/w:rFonts", namespaces=style.element.nsmap)
        for attribute in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
            fonts.attrib.pop(qn(f"w:{attribute}"), None)
    normal = doc.styles["Normal"]
    normal.font.size = Pt(11)
    normal.paragraph_format.space_after = Pt(5)
    normal.paragraph_format.line_spacing = 1.15
    title_style = doc.styles["Title"]
    title_style.font.size = Pt(24)
    border = title_style.element.find("w:pPr/w:pBdr", namespaces=title_style.element.nsmap)
    if border is not None:
        border.getparent().remove(border)
    title = doc.add_heading(sections[0]["title"], level=0)
    title.paragraph_format.space_before = Pt(150)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for text in sections[0]["paragraphs"]:
        doc.add_paragraph(text).alignment = WD_ALIGN_PARAGRAPH.CENTER
    for section in sections[1:]:
        heading = doc.add_heading(section["title"], level=1)
        if section["title"] in ("Реферат", "Введение"):
            heading.paragraph_format.page_break_before = True
        for index, text in enumerate(section["paragraphs"]):
            paragraph = doc.add_paragraph(text)
            if section["title"] == "Список источников":
                paragraph.paragraph_format.keep_with_next = index < len(section["paragraphs"]) - 1
        for data in section.get("tables", []):
            if not data["rows"]:
                continue
            doc.add_heading(data["title"], level=2)
            table = doc.add_table(rows=0, cols=len(data["columns"]))
            borders = OxmlElement("w:tblBorders")
            for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
                border = OxmlElement(f"w:{edge}")
                border.set(qn("w:val"), "single")
                border.set(qn("w:sz"), "4")
                border.set(qn("w:color"), "D9D9D9")
                borders.append(border)
            table._tbl.tblPr.append(borders)

            for index, values in enumerate([data["columns"], *data["rows"]]):
                row = table.add_row()
                properties = row._tr.get_or_add_trPr()
                properties.append(OxmlElement("w:cantSplit"))
                if index == 0:
                    properties.append(OxmlElement("w:tblHeader"))
                for cell, value in zip(row.cells, values):
                    paragraph = cell.paragraphs[0]
                    paragraph.paragraph_format.space_after = Pt(1)
                    run = paragraph.add_run(value)
                    if index == 0:
                        run.bold = True
                        fill = OxmlElement("w:shd")
                        fill.set(qn("w:fill"), "F1F1F1")
                        cell._tc.get_or_add_tcPr().append(fill)
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def report_router(get_facts):
    router = APIRouter(prefix="/api/reports")

    @router.get("/settings")
    def get_settings():
        saved = saved_settings()
        settings = {key: saved[key] for key in ("provider", "base_url", "model")} if saved else None
        return {"providers": PROVIDERS, "settings": settings, "has_key": bool(saved and saved["api_key"])}

    @router.put("/settings")
    def update_settings(settings: ProviderSettings):
        with database() as connection:
            connection.execute("BEGIN IMMEDIATE")
            saved = connection.execute("SELECT * FROM provider WHERE id = 1").fetchone()
            key = credentials(settings, saved)
            connection.execute("""INSERT OR REPLACE INTO provider (id, provider, base_url, model, api_key)
                                  VALUES (1, ?, ?, ?, ?)""",
                               (settings.provider, settings.base_url, settings.model, key))
        return get_settings()

    @router.post("/settings/check")
    def check_connection(settings: ProviderSettings):
        key = credentials(settings, saved_settings())
        completion(
            {"base_url": settings.base_url, "model": settings.model, "api_key": key},
            [{"role": "user", "content": "Ответь одним словом: OK."}], timeout=15,
        )
        return {"message": "Подключение работает. Модель ответила."}

    @router.get("")
    def report_history():
        with database() as connection:
            return [dict(row) for row in connection.execute(
                "SELECT id, created_at, model, version FROM reports ORDER BY created_at DESC"
            )]

    @router.post("", status_code=201)
    def create_report(request: ReportRequest):
        facts = get_facts(request.model)
        settings = saved_settings()
        if not settings:
            raise HTTPException(409, "Сохраните настройки модели для подготовки отчёта.")
        prose = narrative(settings, facts)
        now = datetime.now(timezone.utc)
        report = {"id": str(uuid4()), "created_at": now.isoformat(),
                  "model": facts["model"], "version": facts["version"]}
        sections = report_sections(facts, prose, now.strftime("%d.%m.%Y UTC"))
        content = make_docx(sections)
        with database() as connection:
            connection.execute("""INSERT INTO reports (id, created_at, model, version, docx)
                                  VALUES (:id, :created_at, :model, :version, :docx)""",
                               {**report, "docx": content})
        return {**report, "sections": sections}

    @router.get("/{report_id}/docx")
    def download_report(report_id: UUID):
        with database() as connection:
            row = connection.execute("SELECT docx FROM reports WHERE id = ?", (str(report_id),)).fetchone()
        if not row:
            raise HTTPException(404, "Отчёт не найден.")
        return Response(
            row["docx"],
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="geolens-{report_id}.docx"'},
        )

    return router
