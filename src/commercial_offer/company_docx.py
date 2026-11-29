"""Заполнение русскоязычных шаблонов коммерческих предложений."""
from __future__ import annotations

import copy
import re
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Mapping

from docx import Document

from .proposal import ProposalError

_TOKEN = re.compile(r'\{\{([^{}]+)\}\}')

# Плейсхолдер вида {{prefix_N}} -> (prefix, N).
# Жадный prefix + обязательный завершающий «_» до цифр:
#   {{оборудование_1}} -> ("оборудование_", "1")
#   {{ID_раб_1}}       -> ("ID_раб_", "1")
# Матчится в любом месте текста ячейки (не только «ячейка целиком»).
_INDEXED = re.compile(r"\{\{(?P<prefix>[A-Za-zА-Яа-я_]+_)(?P<n>\d+)\}\}")

# Группы плейсхолдеров, которые живут в одной строке таблицы и должны
# размножаться/удаляться синхронно: (якорный префикс, все префиксы строки).
_ROW_GROUPS = (
    ("услуга_",       ("услуга_", "ID_раб_", "кол_р_", "ед_р_")),
    ("оборудование_", ("оборудование_", "ID_об_", "кол_об_", "ед_об_")),
    ("позиция_",      ("позиция_", "кол_р_", "цена_", "сумма_")),
)

_ANCHOR_TO_HEADING = {
    "услуга_":       "Работы и услуги",
    "оборудование_": "Оборудование и материалы",
    "позиция_":      "Расчёт стоимости",
}

# Заголовок подраздела вида «2.1. …» и раздела вида «2. …»
_MINOR_HEADING = re.compile(r"^(?P<lead>\s*)(?P<major>\d+)\.(?P<minor>\d+)\.\s")
_MAJOR_HEADING = re.compile(r"^(?P<lead>\s*)(?P<major>\d+)\.\s")


# ---------- обход документа ----------

def _paragraphs(document):
    for paragraph in document.paragraphs:
        yield paragraph
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                yield from cell.paragraphs


def _iter_body_paragraphs(document):
    """Абзацы тела документа по порядку (без таблиц/колонтитулов)."""
    yield from document.paragraphs


# ---------- перестройка строк таблиц ----------

def _row_index(row) -> int | None:
    """Возвращает N, если в строке есть якорный плейсхолдер вида {{prefix_N}}."""
    for cell in row.cells:
        for m in _INDEXED.finditer(cell.text):
            return int(m.group("n"))
    return None


def _rewrite_row_index(row, old: int, new: int, prefixes: tuple[str, ...]) -> None:
    """Заменяет во всех ячейках строки {{prefix_old}} -> {{prefix_new}}."""
    for cell in row.cells:
        for paragraph in cell.paragraphs:
            for prefix in prefixes:
                updated = paragraph.text.replace(
                    f"{{{{{prefix}{old}}}}}", f"{{{{{prefix}{new}}}}}"
                )
                if updated != paragraph.text:
                    paragraph.text = updated


def _iter_template_rows(table, anchor_prefix: str):
    """Итератор (row, index) по строкам-шаблонам в порядке документа."""
    for row in table.rows:
        for cell in row.cells:
            for m in _INDEXED.finditer(cell.text):
                if m.group("prefix") == anchor_prefix:
                    yield row, int(m.group("n"))
                    break
            else:
                continue
            break


def _renumber_table_rows(table, anchor_prefix: str) -> None:
    """Нумерует строки данных в столбце «№», сохраняя оформление ячеек."""
    number_columns = [
        i for i, cell in enumerate(table.rows[0].cells)
        if re.fullmatch(r"№(?:\s*п\s*/\s*п\.?)?", cell.text.strip(), re.IGNORECASE)
    ]
    for number, (row, _) in enumerate(_iter_template_rows(table, anchor_prefix), start=1):
        for column in number_columns:
            cell = row.cells[column]
            nodes = cell._tc.xpath(".//w:t")
            if nodes:
                nodes[0].text = str(number)
                for node in nodes[1:]:
                    node.text = ""
            else:
                cell.paragraphs[0].add_run(str(number))


def _resize_table_rows(table, anchor_prefix: str, prefixes: tuple[str, ...],
                       wanted: int) -> None:
    """Приводит число строк-шаблонов с {{anchor_prefix N}} к wanted."""
    template_rows = list(_iter_template_rows(table, anchor_prefix))
    if not template_rows:
        return

    base_row, _ = template_rows[0]
    current = len(template_rows)

    if wanted > current:
        last_tr = template_rows[-1][0]._tr
        for _ in range(current, wanted):
            new_tr = copy.deepcopy(base_row._tr)
            last_tr.addnext(new_tr)
            last_tr = new_tr
    elif wanted < current:
        for row, _ in template_rows[wanted:]:
            row._tr.getparent().remove(row._tr)

    # Нормализуем нумерацию 1..wanted (или 1..current, если wanted==current)
    for i, (row, _) in enumerate(_iter_template_rows(table, anchor_prefix), start=1):
        idx = _row_index(row) or i
        _rewrite_row_index(row, idx, i, prefixes)
    _renumber_table_rows(table, anchor_prefix)


def _table_has_data_rows(table) -> bool:
    """True, если в таблице есть хотя бы одна строка с непустым текстом,
    кроме первой (шапки)."""
    rows = list(table.rows)
    if len(rows) <= 1:
        return False
    return any(any(cell.text.strip() for cell in row.cells) for row in rows[1:])


def resize_template_tables(document, work_count: int, equip_count: int,
                           pos_count: int) -> set[str]:
    """Перестраивает строки таблиц под фактическое число позиций,
    удаляет опустевшие таблицы. Возвращает префиксы удалённых групп."""
    wanted_map = {"услуга_": work_count,
                  "оборудование_": equip_count,
                  "позиция_": pos_count}

    removed: set[str] = set()
    for table in document.tables:
        for anchor, prefixes in _ROW_GROUPS:
            if not list(_iter_template_rows(table, anchor)):
                continue
            _resize_table_rows(table, anchor, prefixes, wanted_map[anchor])
            if wanted_map[anchor] == 0 and not list(_iter_template_rows(table, anchor)):
                removed.add(anchor)

    empty = [t for t in document.tables if not _table_has_data_rows(t)]
    for table in empty:
        tbl = table._tbl
        parent = tbl.getparent()
        if parent is not None:
            parent.remove(tbl)

    return removed


# ---------- перенумерация разделов ----------

def _section_has_content(document, heading_paragraph) -> bool:
    """True, если между этим заголовком и следующим заголовком верхнего
    уровня есть непустой текст или непустая таблица."""
    body = document.element.body
    started = False
    for child in body.iterchildren():
        if child is heading_paragraph._p:
            started = True
            continue
        if not started:
            continue
        tag = child.tag.rsplit('}', 1)[-1]
        if tag == "p":
            text = "".join(child.itertext()).strip()
            if _MAJOR_HEADING.match(text):
                return False  # дошли до следующего раздела
            if text:
                return True
        elif tag == "tbl":
            if any("".join(tc.itertext()).strip()
                   for tc in child.iter() if tc.tag.endswith('}tc')):
                return True
    return False


def _renumber_sections(document, removed_anchors: set[str]) -> None:
    """Удаляет заголовки подразделов, чьи таблицы были удалены, и
    перенумеровывает разделы и подразделы подряд по порядку в документе."""
    # 1) Удалить заголовки подразделов, чьи таблицы были удалены
    titles = {_ANCHOR_TO_HEADING[a] for a in removed_anchors}
    for p in list(_iter_body_paragraphs(document)):
        if any(title in p.text for title in titles):
            p._p.getparent().remove(p._p)

    # 2) Удалить заголовки верхнего уровня без содержимого
    to_remove = []
    for p in _iter_body_paragraphs(document):
        if _MAJOR_HEADING.match(p.text) and not _section_has_content(document, p):
            to_remove.append(p)
    for p in to_remove:
        p._p.getparent().remove(p._p)

    # 3) Перенумеровать верхнеуровневые разделы подряд
    next_major = 0
    for p in _iter_body_paragraphs(document):
        if not _MAJOR_HEADING.match(p.text):
            continue
        next_major += 1
        p.text = _MAJOR_HEADING.sub(
            lambda mm: f"{mm.group('lead')}{next_major}. ",
            p.text, count=1,
        )

    # 4) Перенумеровать подразделы: номер = (новый major родителя).(счётчик)
    current_major = None
    next_minor = 0
    for p in _iter_body_paragraphs(document):
        m_major = _MAJOR_HEADING.match(p.text)
        if m_major:
            current_major = int(m_major.group("major"))
            next_minor = 0
            continue
        if not _MINOR_HEADING.match(p.text):
            continue
        next_minor += 1
        p.text = _MINOR_HEADING.sub(
            lambda mm: f"{mm.group('lead')}{current_major}.{next_minor}. ",
            p.text, count=1,
        )

# ---------- проверка итогов ----------

def _validate_quote_totals(quote: Mapping[str, Any], rows: list[dict]) -> None:
    """Проверяет арифметику полного расчёта перед записью DOCX."""
    try:
        row_total = sum((Decimal(str(item['total'])) for item in rows), Decimal('0'))
        row_discounts = sum((Decimal(str(item['discount_amount'])) for item in rows), Decimal('0'))
        row_subtotal = sum((Decimal(str(item['subtotal'])) for item in rows), Decimal('0'))
        if (row_total != Decimal(str(quote['grand_total']))
                or row_discounts != Decimal(str(quote['discount_total']))
                or row_subtotal != Decimal(str(quote['subtotal']))
                or row_subtotal - row_discounts != row_total):
            raise ProposalError('Итоговые суммы не совпадают с рассчитанными позициями')
    except ProposalError:
        raise
    except (KeyError, ValueError, ArithmeticError) as exc:
        raise ProposalError('Недостаточно данных для проверки итоговых сумм') from exc


# ---------- генерация ----------

def _is_work(category: str | None) -> bool:
    if not category:
        return False
    low = category.lower().strip()
    if low in {"комплектующие", "расходные материалы"}:
        return False
    return any(w in low for w in ("работ", "услуг", "сервис",
                                  "обеспечен", "печать", "копирован", "переплет"))


def generate_company_docx(*, template_path: str | Path, output_path: str | Path,
                          quote: Mapping[str, Any], content: Mapping[str, str],
                          document_date: date | None = None) -> Path:
    """Подставляет данные и проверяет, что в документе не осталось пустых полей."""
    template = Path(template_path)
    if not template.is_file():
        raise ProposalError('Шаблон коммерческого предложения не найден')
    if not quote.get('items') or not quote.get('grand_total'):
        raise ProposalError('Расчёт заказа отсутствует или неполный')

    required = ('описание_задачи_клиента', 'обоснование_выбора_решения',
                'соответствие_требованиям', 'итого_работы', 'итого_оборудование')
    if any(not content.get(field) for field in required):
        raise ProposalError('Не заполнены обязательные разделы коммерческого предложения')

    rows = quote['items']
    if 'subtotal' in quote and all('subtotal' in item for item in rows):
        _validate_quote_totals(quote, rows)

    document = Document(template)

    # 1) динамическая перестройка строк таблиц и удаление опустевших таблиц
    work_count = sum(1 for it in rows if _is_work(it.get("category")))
    equip_count = sum(1 for it in rows if not _is_work(it.get("category")))
    removed_anchors = resize_template_tables(document, work_count, equip_count, len(rows))

    # 2) перенумерация разделов/подразделов после возможного удаления
    _renumber_sections(document, removed_anchors)

    # 3) подготовка значений для подстановки
    discounts = str(quote.get('discount_total', '0.00'))
    totals = {
        'дата_КП': (document_date or date.today()).strftime('%d.%m.%Y'),
        'скидка_процент': 'см. таблицу',
        'скидка_сумма': discounts,
        'итого_к_оплате': quote['grand_total'],
        'НДС': str(sum((Decimal(i.get('tax_included', '0')) for i in rows), Decimal(0))),
    }
    values = {**content, **totals}

    # 4) подстановка значений и проверка на незаполненные плейсхолдеры
    missing = set()
    for paragraph in _paragraphs(document):
        tokens = _TOKEN.findall(paragraph.text)
        for token in tokens:
            if token not in values or values[token] is None or str(values[token]).strip() == '':
                missing.add(token)
        if tokens and not any(token in missing for token in tokens):
            paragraph.text = _TOKEN.sub(lambda m: str(values[m.group(1)]), paragraph.text)
    if missing:
        raise ProposalError('Не заполнены поля шаблона: ' + ', '.join(sorted(missing)))

    # 5) таблица состава — в конце документа, чтобы не менять исходный шаблон
    document.add_heading('Состав коммерческого предложения', level=2)
    table = document.add_table(rows=1, cols=5)
    table.style = 'Table Grid'
    for cell, heading in zip(table.rows[0].cells,
                             ('Наименование', 'Количество', 'Цена', 'Скидка', 'Сумма')):
        cell.text = heading
    for item in rows:
        values_row = (item['name'], str(item['quantity']), str(item['unit_price']),
                      str(item['discount_amount']), str(item['total']))
        for cell, value in zip(table.add_row().cells, values_row):
            cell.text = value

    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    document.save(target)
    Document(target)
    return target
