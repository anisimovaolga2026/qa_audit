#!/usr/bin/env python3
"""Прототип QA Audit для кількісної оцінки якості тест-кейсів.

Прототип реалізує чотири нормалізовані метрики:
M1 - повнота обов'язкових полів;
M2 - унікальність відносно поточного набору тест-кейсів;
M3 - актуальність на основі дати останнього оновлення;
M4 - однозначність на основі невеликого конфігурованого списку
     розпливчастих маркерів.

Інтегральна оцінка — це зважена сума:
Q = 0.4554*M1 + 0.2628*M2 + 0.1409*M3 + 0.1409*M4.

Потрібні лише модулі стандартної бібліотеки Python.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import html
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

# Вагові коефіцієнти інтегральної оцінки Q, отримані методом аналізу ієрархій.
# Сума вагових коефіцієнтів дорівнює 1.0.
WEIGHTS = {
    "M1": 0.4554,
    "M2": 0.2628,
    "M3": 0.1409,
    "M4": 0.1409,
}

# Поля, які вважаються обов'язковими для тест-кейсу і перевіряються метрикою
# M1 (повнота). Це підмножина INPUT_FIELDS — інші поля (наприклад,
# preconditions, status) є допоміжними й на M1 не впливають.
REQUIRED_FIELDS = ("title", "steps", "expected_result", "last_updated")
# Повний перелік колонок, які мають бути присутні у вхідному CSV-файлі
# (перевіряється у load_cases). Порядок значення не має — важлива лише
# наявність усіх цих назв колонок у заголовку файлу.
INPUT_FIELDS = (
    "id",
    "title",
    "preconditions",
    "steps",
    "expected_result",
    "last_updated",
    "status",
)

# Невеликий конфігурований список "розпливчастих" формулювань, які знижують
# метрику M4 (однозначність). Список не є вичерпним і може доповнюватися —
# це евристика, а не повний лінгвістичний аналіз тексту.
VAGUE_MARKERS = (
    "коректно",
    "правильно",
    "нормально",
    "швидко",
    "належним чином",
    "як очікується",
    "і так далі",
    "тощо",
)

# Скільки id тест-кейсів-дублікатів перелічувати в рекомендації; решта
# згортається у "та ще N". Повний перелік завжди є в колонці duplicate_of.
MAX_DUP_REFS = 3

# "Сирий" тест-кейс у тому вигляді, як він зчитаний з CSV-файлу (після
# базового strip(), без нормалізації тексту чи парсингу дат). Це вхідні
# дані для функцій обчислення метрик.
@dataclass(frozen=True)
class TestCase:
    id: str
    title: str
    preconditions: str
    steps: str
    expected_result: str
    last_updated: str
    status: str


# Результат оцінювання одного тест-кейсу: значення всіх чотирьох метрик,
# підсумкова інтегральна оцінка Q, її якісний рівень, текст рекомендацій та
# перелік id тест-кейсів із такою самою назвою (duplicate_of, через "; ").
# Саме об'єкти цього типу записуються у results.csv.
@dataclass(frozen=True)
class Assessment:
    id: str
    m1_completeness: float
    m2_uniqueness: float
    m3_actuality: float
    m4_unambiguity: float
    quality_score: float
    quality_level: str
    recommendations: str
    duplicate_of: str = ""


# --- Нормалізація тексту та дат ---
# Приводить текстове поле до єдиного вигляду для подальшого порівняння/аналізу:
# розкодовує HTML-сутності, уніфікує переноси рядків, схлопує зайві пробіли
# та переводить у нижній регістр.
def normalize_text(value: str) -> str:
    value = html.unescape(value or "")
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    value = re.sub(r"\s+", " ", value).strip().lower()
    return value


# Безпечно парсить рядок дати у форматі ISO (YYYY-MM-DD) в dt.date.
# Повертає None, якщо поле порожнє або дату не вдалося розпізнати
# (використовується метрикою M3 — актуальність).
def parse_date(value: str) -> dt.date | None:
    value = (value or "").strip()
    if not value:
        return None
    # Приймається лише YYYY-MM-DD: у Python 3.11+ fromisoformat розпізнає
    # й інші ISO-формати (наприклад, 20260825), такі значення відкидаються.
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        return dt.date.fromisoformat(value)
    except ValueError:
        return None



# --- Обчислення окремих метрик (M1–M4) ---
# M1 — повнота: частка заповнених обов'язкових полів (REQUIRED_FIELDS)
# від їх загальної кількості. Значення від 0.0 до 1.0.
def metric_completeness(case: TestCase) -> float:
    filled = 0
    for field in REQUIRED_FIELDS:
        if normalize_text(getattr(case, field)):
            filled += 1
    return filled / len(REQUIRED_FIELDS)


# M3 — актуальність: 1.0, якщо тест-кейс оновлювався не пізніше 90 днів тому;
# 0.0, якщо минуло 365 днів і більше; лінійне згасання оцінки в проміжку 90–365 днів.
# 0.0 також, якщо дату останнього оновлення розпізнати не вдалося.
def metric_actuality(case: TestCase, as_of: dt.date) -> float:
    updated = parse_date(case.last_updated)
    if updated is None:
        return 0.0
    age = max(0, (as_of - updated).days)
    # 90 днів — поріг "свіжості": тест-кейс, оновлений не пізніше цього
    # терміну, вважається повністю актуальним (оцінка 1.0).
    if age <= 90:
        return 1.0
    # 365 днів — поріг "застарілості": рік і більше без оновлення — оцінка 0.0.
    if age >= 365:
        return 0.0
    # У проміжку 90–365 днів оцінка лінійно спадає від 1.0 до 0.0.
    # 275 = 365 - 90 — довжина цього перехідного проміжку в днях.
    return (365 - age) / 275


# M4 — однозначність: штрафує тест-кейс за кожне входження "розпливчастого"
# маркера (VAGUE_MARKERS, напр. "коректно", "правильно") в назві, кроках
# та очікуваному результаті. Кожне входження знімає 0.25 бала, мінімум 0.0.
def metric_unambiguity(case: TestCase) -> float:
    text = normalize_text(" ".join((case.title, case.steps, case.expected_result)))
    # Маркер враховується лише як окреме слово або фраза: збіг усередині іншого
    # слова (наприклад, "некоректно" чи "швидкого") нечітким формулюванням не є.
    vague_count = sum(
        len(re.findall(r"(?<!\w)" + re.escape(marker) + r"(?!\w)", text))
        for marker in VAGUE_MARKERS
    )
    # Кожне входження розпливчастого маркера знімає 0.25 бала (тобто вже
    # 4 входження зводять оцінку до 0.0); max(0.0, ...) не дає піти в мінус.
    return max(0.0, 1.0 - 0.25 * vague_count)


# M2 — унікальність: для кожного тест-кейсу в наборі повертає 1.0, якщо його
# (нормалізована) назва непорожня і зустрічається в наборі лише один раз;
# 0.0 — якщо назва порожня або є точним дублікатом іншої назви в наборі.
def uniqueness_scores(cases: Sequence[TestCase]) -> list[float]:
    """Повертає 1 для непорожньої унікальної назви та 0 для точного дубліката/порожньої назви."""
    titles = [normalize_text(case.title) for case in cases]
    # Рахуємо, скільки разів кожна (непорожня) нормалізована назва
    # зустрічається в усьому наборі — це і є перевірка на дублікати.
    counts = {title: titles.count(title) for title in set(titles) if title}
    return [1.0 if title and counts.get(title, 0) == 1 else 0.0 for title in titles]


# Для кожного тест-кейсу повертає id інших тест-кейсів із такою самою
# нормалізованою назвою (тобто з ким саме він дублюється). Правило збігу
# те саме, що в uniqueness_scores: точний збіг, порожні назви не групуються.
# Групування за індексом, а не за id, тому кейс не вважається дублікатом себе.
def duplicate_references(cases: Sequence[TestCase]) -> list[list[str]]:
    groups: dict[str, list[int]] = {}
    for idx, case in enumerate(cases):
        title = normalize_text(case.title)
        if title:
            groups.setdefault(title, []).append(idx)
    refs: list[list[str]] = [[] for _ in cases]
    for indices in groups.values():
        if len(indices) > 1:
            for i in indices:
                refs[i] = [cases[j].id for j in indices if j != i]
    return refs


# Переводить числову інтегральну оцінку Q у якісну (текстову) категорію:
# >=0.80 — «високий», >=0.60 — «прийнятний», інакше — «потребує доопрацювання».
def quality_level(score: float) -> str:
    if score >= 0.80:  # поріг "високого" рівня якості
        return "високий"
    if score >= 0.60:  # поріг "прийнятного" рівня якості
        return "прийнятний"
    return "потребує доопрацювання"  # усе, що нижче 0.60


# --- Формування рекомендацій ---
# За значеннями метрик формує текстовий перелік рекомендацій для конкретного
# тест-кейсу (наприклад, заповнити поля, усунути дублікати, актуалізувати,
# прибрати нечіткі формулювання). Для дубліката в тексті вказується, з якими
# саме тест-кейсами збіг назви (параметр duplicates: список id). Рекомендації
# сортуються за зростанням
# відповідної метрики (найгірший показник — першим). Якщо зауважень немає —
# повертає "суттєвих зауважень не виявлено".
def recommendations_for(metrics: dict[str, float], duplicates: Sequence[str] = ()) -> str:
    items: list[tuple[float, str]] = []
    # M1 < 1.0 означає, що хоча б одне обов'язкове поле не заповнене.
    if metrics["M1"] < 1.0:
        items.append((metrics["M1"], "заповнити відсутні обов'язкові поля"))
    # M2 < 0.75 у цій реалізації фактично означає M2 == 0.0 (дублікат/порожня
    # назва), оскільки uniqueness_scores повертає лише 0.0 або 1.0.
    # Якщо є з ким порівняти, вказуємо id; інакше (порожня назва) загальне формулювання.
    if metrics["M2"] < 0.75:
        if duplicates:
            shown = ", ".join(duplicates[:MAX_DUP_REFS])
            extra = len(duplicates) - MAX_DUP_REFS
            if extra > 0:
                shown += f" та ще {extra}"
            text = f"перевірити тест-кейс на дублювання (збіг назви з: {shown})"
        else:
            text = "перевірити тест-кейс на дублювання з іншими тестами"
        items.append((metrics["M2"], text))
    # M3 < 0.60 — суттєве старіння тест-кейса.
    if metrics["M3"] < 0.60:
        items.append((metrics["M3"], "переглянути та актуалізувати тест-кейс"))
    # M4 < 1.0 означає, що в тексті є хоча б один нечіткий маркер.
    if metrics["M4"] < 1.0:
        items.append((metrics["M4"], "замінити нечіткі формулювання на конкретні перевірювані твердження"))
    if not items:
        return "суттєвих зауважень не виявлено"
    # Сортуємо за зростанням значення метрики, щоб найгостріша проблема
    # (найнижчий бал) йшла в рекомендаціях першою.
    items.sort(key=lambda item: item[0])
    return "; ".join(text for _, text in items)

# --- Обчислення інтегральної оцінки та визначення рівня якості ---
# Для кожного тест-кейсу зі списку рахує всі чотири метрики (M1–M4),
# зважену інтегральну оцінку Q = 0.4554*M1 + 0.2628*M2 + 0.1409*M3 + 0.1409*M4
# (з обмеженням у межах [0.0, 1.0]), відповідний рівень якості та рекомендації,
# і повертає список об'єктів Assessment.
def assess_cases(cases: Sequence[TestCase], as_of: dt.date) -> list[Assessment]:
    uniqueness = uniqueness_scores(cases)
    dup_refs = duplicate_references(cases)
    assessments: list[Assessment] = []
    for idx, case in enumerate(cases):
        metrics = {
            "M1": metric_completeness(case),
            "M2": uniqueness[idx],
            "M3": metric_actuality(case, as_of),
            "M4": metric_unambiguity(case),
        }
        score = sum(WEIGHTS[key] * metrics[key] for key in WEIGHTS)
        score = max(0.0, min(1.0, score))
        assessments.append(
            Assessment(
                id=case.id,
                m1_completeness=metrics["M1"],
                m2_uniqueness=metrics["M2"],
                m3_actuality=metrics["M3"],
                m4_unambiguity=metrics["M4"],
                quality_score=score,
                quality_level=quality_level(score),
                recommendations=recommendations_for(metrics, dup_refs[idx]),
                duplicate_of="; ".join(dup_refs[idx]),
            )
        )
    return assessments


# --- Зчитування та валідація вхідних даних ---
# Читає CSV-файл з тест-кейсами, перевіряє наявність усіх обов'язкових колонок
# (INPUT_FIELDS) і повертає список об'єктів TestCase. Кидає ValueError,
# якщо відсутній заголовок, відсутні потрібні колонки або файл порожній.
def load_cases(path: Path) -> list[TestCase]:
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None:
            raise ValueError("CSV-файл не містить заголовка")
        missing = [field for field in INPUT_FIELDS if field not in reader.fieldnames]
        if missing:
            raise ValueError("У CSV відсутні колонки: " + ", ".join(missing))
        cases: list[TestCase] = []
        for row_number, row in enumerate(reader, start=2):
            # Якщо в CSV не вказано id — генеруємо його з номера рядка
            # (start=2, бо рядок 1 — заголовок), щоб кожен тест-кейс
            # усе одно мав унікальний ідентифікатор для результатів.
            case_id = (row.get("id") or "").strip() or f"ROW-{row_number}"
            cases.append(
                TestCase(
                    id=case_id,
                    title=(row.get("title") or "").strip(),
                    preconditions=(row.get("preconditions") or "").strip(),
                    steps=(row.get("steps") or "").strip(),
                    expected_result=(row.get("expected_result") or "").strip(),
                    last_updated=(row.get("last_updated") or "").strip(),
                    status=(row.get("status") or "").strip(),
                )
            )
    if not cases:
        raise ValueError("CSV-файл не містить тест-кейсів")
    return cases


# --- Запис результатів і побудова SVG-діаграми ---
# Записує детальні результати оцінювання (по кожному тест-кейсу: M1–M4, Q,
# рівень якості, рекомендації, duplicate_of) у CSV-файл results.csv.
def write_results(path: Path, assessments: Sequence[Assessment]) -> None:
    fields = [
        "id",
        "M1_completeness",
        "M2_uniqueness",
        "M3_actuality",
        "M4_unambiguity",
        "Q",
        "quality_level",
        "recommendations",
        "duplicate_of",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for item in assessments:
            writer.writerow(
                {
                    "id": item.id,
                    "M1_completeness": f"{item.m1_completeness:.4f}",
                    "M2_uniqueness": f"{item.m2_uniqueness:.4f}",
                    "M3_actuality": f"{item.m3_actuality:.4f}",
                    "M4_unambiguity": f"{item.m4_unambiguity:.4f}",
                    "Q": f"{item.quality_score:.4f}",
                    "quality_level": item.quality_level,
                    "recommendations": item.recommendations,
                    "duplicate_of": item.duplicate_of,
                }
            )


# --- Агрегована статистика по всьому набору тест-кейсів ---
# Рахує кількість оцінених кейсів, середнє/мінімальне/максимальне значення Q
# та скільки кейсів потрапило до кожного з трьох рівнів якості. Результат
# використовується і в write_summary (для summary.txt), і в консольному
# виводі main(), тому винесений в окрему функцію.
def summarize(assessments: Sequence[Assessment]) -> dict[str, object]:
    scores = [item.quality_score for item in assessments]
    counts = {
        "високий": sum(item.quality_level == "високий" for item in assessments),
        "прийнятний": sum(item.quality_level == "прийнятний" for item in assessments),
        "потребує доопрацювання": sum(
            item.quality_level == "потребує доопрацювання" for item in assessments
        ),
    }
    return {
        "count": len(assessments),
        "mean": sum(scores) / len(scores),
        "min": min(scores),
        "max": max(scores),
        "counts": counts,
    }


# Формує та записує у текстовий файл summary.txt зведену статистику по всьому
# набору тест-кейсів: дату оцінювання, кількість кейсів, середній/мінімальний/
# максимальний Q та розподіл кейсів за рівнями якості.
def write_summary(path: Path, assessments: Sequence[Assessment], as_of: dt.date) -> None:
    summary = summarize(assessments)
    counts = summary["counts"]
    text = (
        f"Дата оцінювання: {as_of.isoformat()}\n"
        f"Кількість тест-кейсів: {summary['count']}\n"
        f"Середній Q: {summary['mean']:.4f}\n"
        f"Мінімальний Q: {summary['min']:.4f}\n"
        f"Максимальний Q: {summary['max']:.4f}\n"
        f"Високий рівень: {counts['високий']}\n"
        f"Прийнятний рівень: {counts['прийнятний']}\n"
        f"Потребує доопрацювання: {counts['потребує доопрацювання']}\n"
    )
    path.write_text(text, encoding="utf-8")


# Будує стовпчикову SVG-діаграму розподілу тест-кейсів за трьома рівнями
# якості (високий / прийнятний / потребує доопрацювання) і зберігає її
# у файл quality_distribution.svg. Використовує лише базові SVG-примітиви,
# без зовнішніх бібліотек.
def write_svg_chart(path: Path, assessments: Sequence[Assessment]) -> None:
    summary = summarize(assessments)
    counts = summary["counts"]
    labels = ["Високий", "Прийнятний", "Доопрацювання"]
    values = [counts["високий"], counts["прийнятний"], counts["потребує доопрацювання"]]
    # Нижче — суто параметри компонування SVG-діаграми (розміри канвасу,
    # відступи, ширина стовпчиків і проміжки між ними), підібрані вручну
    # так, щоб три стовпчики з підписами вміщались і виглядали акуратно.
    # Логіки оцінювання вони не стосуються.
    width, height = 900, 520
    margin_left, margin_bottom, margin_top = 90, 90, 110
    chart_height = height - margin_bottom - margin_top
    max_value = max(max(values), 1)  # max(..., 1) захищає від ділення на 0
    bar_width = 170
    gap = 85
    start_x = 120

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        '<text x="450" y="35" text-anchor="middle" font-family="Arial" font-size="24">Розподіл тест-кейсів за рівнями якості</text>',
        f'<line x1="{margin_left}" y1="{height-margin_bottom}" x2="{width-40}" y2="{height-margin_bottom}" stroke="black" stroke-width="2"/>',
    ]
    for index, (label, value) in enumerate(zip(labels, values)):
        x = start_x + index * (bar_width + gap)
        bar_h = chart_height * value / max_value
        y = height - margin_bottom - bar_h
        parts.append(
            f'<rect x="{x}" y="{y:.1f}" width="{bar_width}" height="{bar_h:.1f}" fill="#d9d9d9" stroke="black"/>'
        )
        parts.append(
            f'<text x="{x+bar_width/2}" y="{y-10:.1f}" text-anchor="middle" font-family="Arial" font-size="22">{value}</text>'
        )
        parts.append(
            f'<text x="{x+bar_width/2}" y="{height-margin_bottom+35}" text-anchor="middle" font-family="Arial" font-size="18">{label}</text>'
        )
    parts.append('</svg>')
    path.write_text("\n".join(parts), encoding="utf-8")


# --- Головна функція-оркестратор ---
# Об'єднує весь конвеєр обробки одного вхідного файлу: створює каталог
# результатів, зчитує тест-кейси (load_cases), оцінює їх (assess_cases)
# і записує три вихідні файли — results.csv, summary.txt та
# quality_distribution.svg. Повертає список оцінок для подальшого
# використання (наприклад, консольного виводу в main()).
def analyze_file(input_path: Path, output_dir: Path, as_of: dt.date) -> list[Assessment]:
    output_dir.mkdir(parents=True, exist_ok=True)
    cases = load_cases(input_path)
    assessments = assess_cases(cases, as_of)
    write_results(output_dir / "results.csv", assessments)
    write_summary(output_dir / "summary.txt", assessments, as_of)
    write_svg_chart(output_dir / "quality_distribution.svg", assessments)
    return assessments

# --- Розбір аргументів командного рядка ---
# Визначає CLI-інтерфейс скрипта:
#   input        — шлях до вхідного CSV-файлу (обов'язковий);
#   --output-dir — каталог для результатів (за замовчуванням "output");
#   --as-of      — дата, відносно якої рахується актуальність (M3);
#                  за замовчуванням — сьогоднішня дата.
def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Оцінювання якості тест-кейсів за чотирма метриками."
    )
    parser.add_argument("input", type=Path, help="Вхідний CSV-файл")
    parser.add_argument(
        "--output-dir", type=Path, default=Path("output"), help="Каталог результатів"
    )
    parser.add_argument(
        "--as-of",
        type=str,
        default=dt.date.today().isoformat(),
        help="Дата оцінювання у форматі YYYY-MM-DD",
    )
    return parser.parse_args(argv)

# --- Точка входу CLI ---
# Розбирає аргументи, парсить дату --as-of, запускає analyze_file() і
# виводить у консоль коротке резюме. У разі помилки вхідних даних
# (некоректний CSV, файл не знайдено тощо) друкує повідомлення в stderr
# і повертає код виходу 2, щоб зовнішні скрипти могли розпізнати збій.
def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        as_of = dt.date.fromisoformat(args.as_of)
        assessments = analyze_file(args.input, args.output_dir, as_of)
    except (ValueError, OSError) as exc:
        print(f"ПОМИЛКА: {exc}", file=sys.stderr)
        return 2
    summary = summarize(assessments)
    print(f"Оброблено тест-кейсів: {summary['count']}")
    print(f"Середній Q: {summary['mean']:.4f}")
    print(f"Результати: {args.output_dir.resolve()}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
