"""Source-backed calculations for explicitly confirmed standard cases."""
import argparse
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
import json
from pathlib import Path
import re

from soliq import editions, item, known_history, outlook, signature, version_on
from tools.import_lexuz import effective, today

CASES = {
    "property": ("soliq", ("410", "411", "412", "413", "414", "415", "416", "417"), "415", "mol-mulk solig‘i"),
    "vat": ("soliq", ("237", "238", "239", "243", "247", "248", "258"), "258", "QQS realizatsiya soliq stavkasi"),
    "turnover": ("soliq", ("461", "462", "463", "464", "465", "467", "468"), "467", "aylanmadan olinadigan soliq"),
    "profit": ("soliq", ("294", "295", "296", "305", "306", "337"), "337", "foyda solig‘i"),
    "income": ("soliq", ("369", "370", "371", "378", "381", "389"), "381", "xodimning ish haqi jismoniy shaxs daromad solig‘i"),
    "social": ("soliq", ("402", "403", "404", "405", "408"), "405", "ijtimoiy soliq ish haqi"),
    "leave": ("labor", ("217", "221", "233", "257"), None, "har yilgi mehnat ta’tili haqi"),
    "depreciation": ("bhms5", ("3", "32", "33", "34", "35", "38", "39"), None, "BHMS asosiy vosita amortizatsiyasi"),
}
RATE_PATTERN = {
    "property": r"Soliq stavkasi, agar ushbu moddada boshqacha qoida nazarda tutilmagan b[oʻ‘’ʼ']+lsa, (\d+(?:[,.]\d+)?) foiz miqdorida",
    "vat": r"Agar ushbu Kodeksning 36-bobida boshqacha qoida belgilanmagan b[oʻ‘’ʼ']+lsa, soliq stavkasi (\d+(?:[,.]\d+)?) foiz miqdorida",
    "turnover": r"(?m)^1\.?\s*\|\s*Iqtisodiyotning barcha tarmoqlaridagi soliq to[^|]+mustasno\s*\|\s*(\d+(?:[,.]\d+)?)\s*$",
    "income": r"b[oʻ‘’ʼ']+lsa, (\d+(?:[,.]\d+)?) foizlik soliq stavkasi b[oʻ‘’ʼ']+yicha soliq solinadi",
    "social": r"(?m)^1\.?\s*\|\s*Soliq to[^|]+mustasno\s*\|\s*(\d+(?:[,.]\d+)?)\s*$",
    "profit": r"(?m)^12\.?\s*\|\s*Qolgan soliq to[^|]+mustasno\s*\|\s*(\d+(?:[,.]\d+)?)\s*$",
}
PROFILE_FIELDS = {"legal_entity", "vat_registered", "tax_regime", "reporting_standard", "region", "activity"}
REGIMES = {"turnover", "profit"}


class CaseUnavailable(ValueError):
    pass


def read_object(path):
    with Path(path).open(encoding="utf-8") as handle:
        value = json.load(handle, parse_float=Decimal)
    if not isinstance(value, dict):
        raise ValueError("JSON obyekti kutilgan.")
    return value


def amount(value, name):
    if isinstance(value, bool) or not isinstance(value, (str, int, Decimal)):
        raise ValueError(f"{name}: son yoki o‘nli son satri kerak.")
    try:
        number = Decimal(value)
    except InvalidOperation as error:
        raise ValueError(f"{name}: son noto‘g‘ri.") from error
    if not number.is_finite() or not 0 <= number <= Decimal("1e21") or number.as_tuple().exponent < -8:
        raise ValueError(f"{name}: manfiy bo‘lmagan son va ko‘pi bilan 8 kasr xonasi kerak.")
    return number


def money(value):
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def observation(source, as_of, day, forecast=False):
    records = editions(source)
    if not forecast:
        document = version_on(records, day)
    else:
        latest = known_history(records)
        if not latest or latest["checked_on"] != as_of.isoformat():
            raise CaseUnavailable("Kuzatuv sanasidagi rasmiy tahrirlar ro‘yxati mavjud emas.")
        if latest.get("repealed_on") and day.isoformat() >= latest["repealed_on"]:
            raise CaseUnavailable("Bu hujjat kelgusi sanada kuchini yo‘qotadi.")
        candidates = [version for version in latest["history"] if effective(version) <= day]
        document = next((entry for entry in records if candidates and entry["edition"] == candidates[-1]), None)
    if document is None:
        raise CaseUnavailable(f"{day.isoformat()} uchun rasmiy tahrir yuklanmagan.")
    return document


def legal_basis(document, sections):
    units = {unit["id"]: unit for unit in document["sections"]}
    if any(key not in units for key in sections):
        raise CaseUnavailable("Hisobga kerakli modda yoki bandning matni yetishmaydi.")
    return {key: units[key] for key in sections}


def rate_from_text(kind, unit):
    raw = "\n".join(passage["text"] for passage in unit["paragraphs"])
    pattern = RATE_PATTERN[kind]
    matches = list(re.finditer(pattern, raw))
    if len(matches) != 1:
        raise CaseUnavailable("Umumiy stavkani shu tahrir matnidan bir qiymatli aniqlab bo‘lmadi.")
    start, end = matches[0].span(1)
    return Decimal(matches[0][1].replace(",", ".")), raw[:start] + "{rate}" + raw[end:]


def eligible(kind, profile, facts):
    if facts.get("standard_case_confirmed") is not True:
        raise ValueError("Tegishli umumiy qoida va istisnolar tekshirilgach standard_case_confirmed=true kiriting.")
    if kind not in {"depreciation", "leave"} and profile.get("legal_entity") is not True:
        raise ValueError("Ushbu hisob yuridik shaxs uchun. Profilda legal_entity=true bo‘lishi kerak.")
    if kind == "income" and facts.get("resident_employee_confirmed") is not True:
        raise ValueError("Ish haqi bo‘yicha ushbu hisob uchun xodimning rezidentligini tasdiqlash kerak.")
    if kind == "vat" and profile.get("vat_registered") is not True:
        raise ValueError("Bir operatsiya QQS hisobi uchun QQS maqomi tasdiqlanishi kerak.")
    if kind in REGIMES and profile.get("tax_regime") != kind:
        raise ValueError("Korxona profilidagi soliq rejimi tanlangan hisobga mos kelishi kerak.")
    if kind == "depreciation" and profile.get("reporting_standard") != "BHMS":
        raise ValueError("Ushbu kalkulyator 5-son BHMS bo‘yicha to‘g‘ri chiziqli amortizatsiyani hisoblaydi.")
    if kind == "property" and not profile.get("region"):
        raise ValueError("Mol-mulk joylashgan hududni profilda ko‘rsating.")


def compute(kind, data, rate):
    if kind == "property":
        months = data.get("month_end_values")
        if not isinstance(months, list) or len(months) != 12:
            raise ValueError("To‘liq yil uchun month_end_values maydoniga 12 ta oy oxiri qiymatini kiriting.")
        values = [amount(value, f"{index}-oy") for index, value in enumerate(months, 1)]
        area = amount(data.get("area_m2"), "area_m2")
        minimum = amount(data.get("verified_minimum_per_m2"), "verified_minimum_per_m2")
        if not area or not minimum:
            raise ValueError("Maydon va hudud bo‘yicha tasdiqlangan eng kam qiymat musbat bo‘lishi kerak.")
        average = sum(values) / 12
        floor = area * minimum
        base = max(average, floor)
        return base * rate / 100, {"formula": "max(oy oxiri qiymatlari yig‘indisi / 12, maydon × minimum) × stavka / 100",
                                    "average_annual_book_value": money(average), "minimum_base": money(floor),
                                    "taxable_base": money(base)}
    if kind == "leave":
        daily = amount(data.get("verified_average_daily_pay"), "verified_average_daily_pay")
        days = amount(data.get("verified_paid_days"), "verified_paid_days")
        if days != days.to_integral_value():
            raise ValueError("Ta’til uchun haq to‘lanadigan kunlar butun son bo‘lishi kerak.")
        return daily * days, {"formula": "tasdiqlangan o‘rtacha kunlik ish haqi × haq to‘lanadigan kunlar",
                              "average_daily_pay": money(daily), "paid_days": int(days),
                              "scope": "ta’til haqi, soliqlar ushlanmasidan oldin"}
    if kind == "depreciation":
        cost = amount(data.get("cost"), "cost")
        residual = amount(data.get("residual_value"), "residual_value")
        years = amount(data.get("life_years"), "life_years")
        if residual > cost or not years:
            raise ValueError("Tugatish qiymati tannarxdan oshmasligi va xizmat muddati musbat bo‘lishi kerak.")
        base = cost - residual
        return base / years, {"formula": "(boshlang‘ich qiymat − tugatish qiymati) / foydali xizmat yillari",
                              "depreciable_amount": money(base), "scope": "bir to‘liq yil uchun buxgalteriya xarajati"}
    if kind == "vat":
        price = amount(data.get("price"), "price")
        included = data.get("vat_included")
        if not isinstance(included, bool):
            raise ValueError("Narx QQS bilan yoki QQSsizligini vat_included orqali belgilang.")
        tax = price * rate / (100 + rate) if included else price * rate / 100
        return tax, {"formula": "narx × stavka / (100 + stavka)" if included else "narx × stavka / 100",
                     "net_price": money(price - tax if included else price),
                     "gross_price": money(price if included else price + tax),
                     "scope": "bitta realizatsiya operatsiyasi bo‘yicha QQS"}
    base = amount(data.get("taxable_base"), "taxable_base")
    return base * rate / 100, {"formula": "tasdiqlangan soliq bazasi × umumiy stavka / 100",
                               "taxable_base": money(base),
                               "scope": "umumiy stavka bo‘yicha hisoblangan soliq, hisob-kitobdagi to‘lovlardan oldin"}


def calculate(kind, profile, facts, day, as_of, target=None):
    if day > as_of or (target and target < as_of):
        raise ValueError("Bazaviy sana kuzatuv sanasidan keyin, kelgusi sana esa undan oldin bo‘lmasligi kerak.")
    eligible(kind, profile, facts)
    source, sections, rate_id, topic = CASES[kind]
    current = observation(source, as_of, day)
    units = legal_basis(current, sections)
    rate, rate_shape = rate_from_text(kind, units[rate_id]) if rate_id else (None, None)
    with localcontext() as ctx:
        ctx.prec = 50
        value, steps = compute(kind, facts, rate)
        result = {"calculation": kind, "date": day.isoformat(), "currency": "UZS",
                  "amount": money(value), "rate_percent": str(rate) if rate is not None else None,
                  "steps": steps, "sources": [item(current, unit, []) for unit in units.values()]}
        if target:
            evidence = outlook(topic, day, as_of, target)
            result["published_changes"] = [
                change for change in evidence["published_changes"]
                if change["source_id"] != source or change.get("reference", "").split("-")[0] in sections
                or "reference" not in change
            ]
            result["draft_references"] = evidence["portal_projects"]["matches"]
            result["draft_scenarios"] = evidence["draft_scenarios"]
            result["comparison_coverage"] = evidence["source_coverage"]
            comparison = {"date": target.isoformat(), "as_of": as_of.isoformat()}
            result["comparison"] = comparison
            try:
                future = observation(source, as_of, target, forecast=True)
                after = legal_basis(future, sections)
                updated_rate, updated_shape = rate_from_text(kind, after[rate_id]) if rate_id else (None, None)
                changed = [key for key in sections if key != rate_id and signature(units[key]) != signature(after[key])]
                if changed or rate_shape != updated_shape:
                    raise CaseUnavailable("Hisobning tatbiq doirasi yoki shartlari o‘zgargan. Kelgusi bazani qayta tasdiqlash kerak.")
                comparison["sources"] = [item(future, unit, []) for unit in after.values()]
                if facts.get("compare_same_inputs") is not True:
                    raise CaseUnavailable("Bir xil baza va sharoitni solishtirish uchun compare_same_inputs=true kerak.")
                projected, _ = compute(kind, facts, updated_rate)
                comparison.update({"status": "bir xil ma’lumotlar bo‘yicha ssenariy",
                                   "rate_percent": str(updated_rate) if updated_rate is not None else None,
                                   "amount": money(projected), "delta": money(Decimal(money(projected)) - Decimal(money(value)))})
            except CaseUnavailable as error:
                comparison.update({"status": "sonli farq aniqlanmadi", "reason": str(error)})
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=CASES)
    parser.add_argument("--profile", type=Path, default=Path("private/company.json"))
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--date", type=date.fromisoformat, required=True)
    parser.add_argument("--as-of", type=date.fromisoformat, default=today())
    parser.add_argument("--through", type=date.fromisoformat)
    args = parser.parse_args()
    try:
        profile = {key: value for key, value in read_object(args.profile).items() if key in PROFILE_FIELDS}
        result = calculate(args.kind, profile, read_object(args.input), args.date, args.as_of, args.through)
    except (ValueError, OSError, ArithmeticError) as error:
        parser.exit(1, f"Hisob bajarilmadi: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
